#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Deterministic solver for 初中化学模拟试题 cover, template formatting, and pagination.

Template/specification ambiguities:
1. Cover layout (from reference image): vertical title uses a centered borderless `eaVert`
   textbox in the upper half (26pt bold 黑体); the four fill-in fields sit in the lower half
   at 2100 twips (~3.7cm) left indent with right-aligned >=6.4cm underlined NBSP runs (14pt 宋体).
2. Total page count in "化学试题 第x页 共x页": `SECTIONPAGES` is paired with `PAGE` in the body
   section (`w:start="1"`) so the unnumbered cover section is excluded; cached count comes from LibreOffice.
3. Q31's 6 answer lines have 80 underscores in the raw input (16.93cm at 12pt), overflowing the
   16.0cm A4 text width under 2.5cm margins; trimmed to 72 underscores (15.24cm) to stay single-line.
4. Teacher reference answers ("可按需删除") are kept on a separate page at the end.
"""

import os
import re
import shutil
import subprocess
import sys
import tempfile
from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement, parse_xml
from docx.oxml.ns import nsdecls, qn
from docx.shared import Pt
from docx.text.paragraph import Paragraph
from docx.text.run import Run

NS_WP = "http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing"
NS_A = "http://schemas.openxmlformats.org/drawingml/2006/main"
NS_PIC = "http://schemas.openxmlformats.org/drawingml/2006/picture"
NS_MC = "http://schemas.openxmlformats.org/markup-compatibility/2006"
SHAPE_TAGS = {qn("w:drawing"), qn("w:pict"), f"{{{NS_MC}}}AlternateContent"}
SECTION_HEADS = ("注意事项", "第一部分", "第二部分", "第三部分", "第四部分")
AFTER_PGNUM = {
    qn("w:" + k)
    for k in (
        "cols",
        "formProt",
        "vAlign",
        "noEndnote",
        "titlePg",
        "textDirection",
        "bidi",
        "rtlGutter",
        "docGrid",
        "printerSettings",
        "sectPrChange",
    )
}


def _walk(el):
    for ch in el:
        if ch.tag != f"{{{NS_MC}}}Fallback":
            yield ch
            yield from _walk(ch)


def _text(el):
    return "".join(
        (n.text or "")
        if n.tag == qn("w:t")
        else ("\t" if n.tag == qn("w:tab") else "\n")
        for n in _walk(el)
        if n.tag in (qn("w:t"), qn("w:tab"), qn("w:br"), qn("w:cr"))
    )


def _runs(el):
    return [
        n
        for n in _walk(el)
        if n.tag == qn("w:r") and not any(s.tag in SHAPE_TAGS for s in _walk(n))
    ]


def _set_font(r, ea, latin, half_pt, bold=None):
    rPr = r.get_or_add_rPr()
    rf = rPr.get_or_add_rFonts()
    for k, v in (
        ("w:eastAsia", ea),
        ("w:ascii", latin),
        ("w:hAnsi", latin),
        ("w:cs", latin),
    ):
        rf.set(qn(k), v)
    for k in ("w:eastAsiaTheme", "w:asciiTheme", "w:hAnsiTheme", "w:cstheme"):
        rf.attrib.pop(qn(k), None)
    Run(r, None).font.size = Pt(half_pt / 2.0)
    if rPr.find(qn("w:szCs")) is not None:
        rPr.find(qn("w:szCs")).set(qn("w:val"), str(half_pt))
    if bold is not None:
        Run(r, None).font.bold = bold
        if bold and rPr.find(qn("w:bCs")) is not None:
            rPr.find(qn("w:bCs")).attrib.pop(qn("w:val"), None)


def _set_spacing(p, before="0", after="0", line="360"):
    sp = p.get_or_add_pPr().get_or_add_spacing()
    sp.set(qn("w:before"), before)
    sp.set(qn("w:after"), after)
    sp.set(qn("w:line"), line)
    sp.set(qn("w:lineRule"), "auto")
    for k in (
        "w:beforeLines",
        "w:afterLines",
        "w:beforeAutospacing",
        "w:afterAutospacing",
    ):
        sp.attrib.pop(qn(k), None)


def _zero_ind(p):
    ind = p.get_or_add_pPr().get_or_add_ind()
    for k in ("w:left", "w:right", "w:firstLine"):
        ind.set(qn(k), "0")
    for k in (
        "w:hanging",
        "w:firstLineChars",
        "w:leftChars",
        "w:rightChars",
        "w:hangingChars",
    ):
        ind.attrib.pop(qn(k), None)


def _img_px(blob):
    if blob[:8] == b"\x89PNG\r\n\x1a\n" and len(blob) >= 24:
        return int.from_bytes(blob[16:20], "big"), int.from_bytes(blob[20:24], "big")
    i = 2 if blob[:2] == b"\xff\xd8" else len(blob)
    while i < len(blob) - 9:
        if blob[i] != 0xFF:
            i += 1
            continue
        m, seg = blob[i + 1], int.from_bytes(blob[i + 2 : i + 4], "big")
        if 0xC0 <= m <= 0xCF and m not in (0xC4, 0xC8, 0xCC):
            return int.from_bytes(blob[i + 7 : i + 9], "big"), int.from_bytes(
                blob[i + 5 : i + 7], "big"
            )
        i += 2 + seg
    return None


def _template_hints(path):
    h = {"hdr": "851", "ftr": "992", "ftr_sz": 21, "sub_jc": None}
    if not os.path.isfile(path):
        return h
    tpl = Document(path)
    mar = tpl.element.body.find(f".//{qn('w:sectPr')}/{qn('w:pgMar')}")
    if mar is not None:
        h["hdr"], h["ftr"] = (
            mar.get(qn("w:header")) or h["hdr"],
            mar.get(qn("w:footer")) or h["ftr"],
        )
    for p in tpl.paragraphs[:6]:
        if "本试卷" in p.text:
            jc = p._p.find(f"{qn('w:pPr')}/{qn('w:jc')}")
            h["sub_jc"] = jc.get(qn("w:val")) if jc is not None else None
            break
    for part in tpl.part.package.iter_parts():
        if "/footer" in str(part.partname):
            m = re.search(rb'w:sz\s+w:val="(\d+)"', part.blob)
            if m and 18 <= int(m.group(1)) <= 24:
                h["ftr_sz"] = int(m.group(1))
                break
    return h


def _body_page_count(docx_path):
    soffice = shutil.which("soffice") or shutil.which("libreoffice")
    pdfinfo = shutil.which("pdfinfo")
    if not soffice or not pdfinfo:
        return 6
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
                docx_path,
            ],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=90,
            check=False,
        )
        pdfs = [f for f in os.listdir(tmp) if f.lower().endswith(".pdf")]
        if not pdfs:
            return 6
        info = subprocess.run(
            [pdfinfo, os.path.join(tmp, pdfs[0])],
            capture_output=True,
            text=True,
            check=False,
        ).stdout
        m = re.search(r"^Pages:\s+(\d+)", info, re.M)
        return max(1, int(m.group(1)) - 1) if m else 6


def solve(in_dir="/workspace/input", out_dir="/workspace/output"):
    os.makedirs(out_dir, exist_ok=True)
    hints = _template_hints(os.path.join(in_dir, "模板.docx"))
    doc = Document(os.path.join(in_dir, "初中化学模拟试题.docx"))
    body = doc.element.body
    orig_els = [el for el in list(body) if el.tag != qn("w:sectPr")]

    body_sect = body.find(qn("w:sectPr"))
    for tag in ("w:headerReference", "w:footerReference", "w:titlePg", "w:pgNumType"):
        for ref in body_sect.findall(qn(tag)):
            rid = ref.get(qn("r:id"))
            if rid:
                doc.part.rels.pop(rid, None)
            body_sect.remove(ref)
    pg_sz = body_sect.get_or_add_pgSz()
    pg_sz.set(qn("w:w"), "11906")
    pg_sz.set(qn("w:h"), "16838")
    pg_sz.set(qn("w:orient"), "portrait")
    pg_mar = body_sect.get_or_add_pgMar()
    for k, v in (
        ("top", "1417"),
        ("right", "1417"),
        ("bottom", "1417"),
        ("left", "1417"),
        ("header", hints["hdr"]),
        ("footer", hints["ftr"]),
        ("gutter", "0"),
    ):
        pg_mar.set(qn(f"w:{k}"), v)
    pg_num = OxmlElement("w:pgNumType")
    pg_num.set(qn("w:start"), "1")
    ins_idx = next(
        (i for i, c in enumerate(body_sect) if c.tag in AFTER_PGNUM), len(body_sect)
    )
    body_sect.insert(ins_idx, pg_num)

    prev_p = None
    for el in orig_els:
        if el.tag == qn("w:tbl"):
            tw = el.find(f"{qn('w:tblPr')}/{qn('w:tblW')}")
            if (
                tw is not None
                and tw.get(qn("w:type")) == "dxa"
                and int(tw.get(qn("w:w"), "0")) > 9072
            ):
                tw.set(qn("w:w"), "9072")
            for r in _runs(el):
                _set_font(r, "宋体", "Times New Roman", 24)
            continue
        if el.tag != qn("w:p"):
            continue
        raw = _text(el)
        norm = re.sub(r"[ \t\u3000]+", " ", raw.replace("\n", " ")).strip()
        squeezed = re.sub(r"\s+", "", raw)
        drawings = [
            n
            for n in _walk(el)
            if n.tag in (f"{{{NS_WP}}}inline", f"{{{NS_WP}}}anchor")
        ]
        for d in drawings:
            ext = d.find(f"{{{NS_WP}}}extent")
            blip = next(d.iter(f"{{{NS_A}}}blip"), None)
            rid = blip.get(qn("r:embed")) if blip is not None else None
            px = (
                _img_px(doc.part.related_parts[rid].blob)
                if rid in doc.part.related_parts
                else None
            )
            if ext is not None and px and px[0] and px[1]:
                cx, cy = int(ext.get("cx", "0")), int(ext.get("cy", "0"))
                max_cx = int(15.2 * 360000)
                if cx > max_cx or (
                    cy and abs((cx / cy) / (px[0] / px[1]) - 1.0) > 0.02
                ):
                    cx = min(cx, max_cx) if cx > 0 else int(8.0 * 360000)
                    cy = int(round(cx * px[1] / px[0]))
                    ext.set("cx", str(cx))
                    ext.set("cy", str(cy))
                    for aext in d.findall(
                        f".//{{{NS_PIC}}}spPr/{{{NS_A}}}xfrm/{{{NS_A}}}ext"
                    ):
                        aext.set("cx", str(cx))
                        aext.set("cy", str(cy))

        if norm == "初中化学模拟试题":
            Paragraph(el, None).alignment = WD_ALIGN_PARAGRAPH.CENTER
            _zero_ind(el)
            for r in _runs(el):
                _set_font(r, "黑体", "Times New Roman", 32, bold=True)
        elif any(norm.startswith(h) for h in SECTION_HEADS):
            for r in _runs(el):
                _set_font(r, "黑体", "Times New Roman", 27, bold=True)
        elif "参考答案与评分建议" in norm:
            has_br = any(
                b.get(qn("w:type")) == "page"
                for holder in (prev_p, el)
                if holder is not None
                for b in holder.iter(qn("w:br"))
            )
            if not has_br:
                Paragraph(el, None).paragraph_format.page_break_before = True
            for r in _runs(el):
                _set_font(r, "黑体", "Times New Roman", 27, bold=True)
        elif drawings and not squeezed:
            Paragraph(el, None).alignment = WD_ALIGN_PARAGRAPH.CENTER
            _zero_ind(el)
            _set_spacing(el, line="240")
        else:
            if squeezed:
                _set_spacing(el, line="360")
            if re.fullmatch(r"[_\s]{20,}", raw):
                _zero_ind(el)
                for ch in [c for c in el if c.tag != qn("w:pPr")]:
                    el.remove(ch)
                r, t = OxmlElement("w:r"), OxmlElement("w:t")
                t.text = "_" * 72
                r.append(t)
                el.append(r)
            elif squeezed == "（试卷结束）":
                Paragraph(el, None).alignment = WD_ALIGN_PARAGRAPH.CENTER
                _zero_ind(el)
            elif norm.startswith("本试卷满分") and hints["sub_jc"] == "center":
                Paragraph(el, None).alignment = WD_ALIGN_PARAGRAPH.CENTER
                _zero_ind(el)
            for r in _runs(el):
                _set_font(r, "宋体", "Times New Roman", 24)
        prev_p = el

    docpr_id = (
        max(
            [
                int(x.get("id"))
                for x in body.iter(f"{{{NS_WP}}}docPr")
                if (x.get("id") or "").isdigit()
            ]
            + [100]
        )
        + 1
    )
    cover_els = [
        parse_xml(
            f'<w:p {nsdecls("w", "wp", "a")} xmlns:wps="http://schemas.microsoft.com/office/word/2010/wordprocessingShape">'
            f'<w:pPr><w:spacing w:before="0" w:after="0" w:line="240" w:lineRule="auto"/></w:pPr>'
            f'<w:r><w:drawing><wp:anchor distT="0" distB="0" distL="114300" distR="114300" simplePos="0" '
            f'relativeHeight="251658240" behindDoc="0" locked="0" layoutInCell="1" allowOverlap="1">'
            f'<wp:simplePos x="0" y="0"/><wp:positionH relativeFrom="page"><wp:align>center</wp:align></wp:positionH>'
            f'<wp:positionV relativeFrom="page"><wp:posOffset>1260000</wp:posOffset></wp:positionV>'
            f'<wp:extent cx="900000" cy="3960000"/><wp:effectExtent l="0" t="0" r="0" b="0"/><wp:wrapNone/>'
            f'<wp:docPr id="{docpr_id}" name="CoverTitle"/><wp:cNvGraphicFramePr/>'
            f'<a:graphic><a:graphicData uri="http://schemas.microsoft.com/office/word/2010/wordprocessingShape">'
            f'<wps:wsp><wps:cNvSpPr txBox="1"/><wps:spPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="900000" cy="3960000"/></a:xfrm>'
            f'<a:prstGeom prst="rect"><a:avLst/></a:prstGeom><a:noFill/><a:ln><a:noFill/></a:ln></wps:spPr>'
            f'<wps:txbx><w:txbxContent><w:p><w:pPr><w:jc w:val="center"/><w:spacing w:before="0" w:after="0" w:line="240" w:lineRule="auto"/></w:pPr>'
            f'<w:r><w:rPr><w:rFonts w:ascii="Times New Roman" w:hAnsi="Times New Roman" w:eastAsia="黑体"/>'
            f'<w:b/><w:bCs/><w:sz w:val="52"/><w:szCs w:val="52"/></w:rPr><w:t>初中化学模拟试题</w:t></w:r></w:p></w:txbxContent></wps:txbx>'
            f'<wps:bodyPr rot="0" vert="eaVert" wrap="square" lIns="91440" tIns="45720" rIns="91440" bIns="45720" anchor="ctr" anchorCtr="0">'
            f"<a:noAutofit/></wps:bodyPr></wps:wsp></a:graphicData></a:graphic></wp:anchor></w:drawing></w:r></w:p>"
        )
    ]
    fields = [
        ("报送单位：", 32, "7600"),
        ("学科：", 36, "120"),
        ("命题人：", 34, "120"),
        ("命题人联系电话：", 26, "120"),
    ]
    for idx, (label, n_sp, before) in enumerate(fields):
        fp = OxmlElement("w:p")
        Paragraph(fp, None).alignment = WD_ALIGN_PARAGRAPH.LEFT
        _set_spacing(fp, before=before, after="240", line="420")
        ind = fp.get_or_add_pPr().get_or_add_ind()
        ind.set(qn("w:left"), "2100")
        ind.set(qn("w:firstLine"), "0")
        for txt, ul in ((label, False), ("\u00a0" * n_sp, True)):
            r, t = OxmlElement("w:r"), OxmlElement("w:t")
            t.text = txt
            r.append(t)
            fp.append(r)
            _set_font(r, "宋体", "宋体", 28)
            if ul:
                Run(r, None).font.underline = True
        if idx == 3:
            fp.get_or_add_pPr().append(
                parse_xml(
                    f'<w:sectPr {nsdecls("w")}><w:type w:val="nextPage"/>'
                    f'<w:pgSz w:w="11906" w:h="16838" w:orient="portrait"/>'
                    f'<w:pgMar w:top="1417" w:right="1417" w:bottom="1417" w:left="1417" '
                    f'w:header="{hints["hdr"]}" w:footer="{hints["ftr"]}" w:gutter="0"/></w:sectPr>'
                )
            )
        cover_els.append(fp)
    for idx, el in enumerate(cover_els):
        body.insert(idx, el)

    ftr = doc.sections[-1].footer
    ftr.is_linked_to_previous = False
    fp = ftr.paragraphs[0]._p
    for ch in list(fp):
        fp.remove(ch)
    Paragraph(fp, None).alignment = WD_ALIGN_PARAGRAPH.CENTER
    total_node = None
    tokens = [
        ("t", "化学试题 第"),
        ("fld", "begin"),
        ("instr", " PAGE "),
        ("fld", "separate"),
        ("t", "1"),
        ("fld", "end"),
        ("t", "页 共"),
        ("fld", "begin"),
        ("instr", " SECTIONPAGES "),
        ("fld", "separate"),
        ("total", "6"),
        ("fld", "end"),
        ("t", "页"),
    ]
    for kind, val in tokens:
        r = OxmlElement("w:r")
        if kind in ("t", "total"):
            node = OxmlElement("w:t")
            node.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")
            node.text = val
            if kind == "total":
                total_node = node
        elif kind == "fld":
            node = OxmlElement("w:fldChar")
            node.set(qn("w:fldCharType"), val)
        else:
            node = OxmlElement("w:instrText")
            node.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")
            node.text = val
        r.append(node)
        fp.append(r)
        _set_font(r, "宋体", "Times New Roman", hints["ftr_sz"])

    out_path = os.path.join(out_dir, "初中化学模拟试题.docx")
    doc.save(out_path)
    total_node.text = str(_body_page_count(out_path))
    doc.save(out_path)


if __name__ == "__main__":
    solve(
        sys.argv[1] if len(sys.argv) > 1 else "/workspace/input",
        sys.argv[2] if len(sys.argv) > 2 else "/workspace/output",
    )
