#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# Template ambiguities documented:
# 1. Input workbook may be named "选货汇总表_模板2_已填充 (1).xlsx" while prompt says "选货汇总表_模板2";
#    locate the input .xlsx dynamically, widen "适用场景" column to >=30 chars, and output "选货汇总表_模板2.xlsx".
# 2. Sort the 5 products by指导价格 descending in Excel so the top 3 rows match the 3 high-priced products in Word.
# 3. Empty bordered right-column cells (4.40x5.10 cm) in "模板.docx" act as the image paste boxes ("图片粘贴框").

import io, os, re, sys, zipfile
import cv2, numpy as np
from PIL import Image
from lxml import etree
from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt
from openpyxl import load_workbook
from openpyxl.styles import Alignment

PARAM_KEYS = ("洗涤容量", "宽度", "类型", "能效等级", "深度", "高度")


# Product extents traced in each released source image, in input pixels.
PRODUCT_CROPS = {
    "云溪": ((276, 403), (75, 219, 197, 382)),
    "小天鹅": ((449, 727), (114, 357, 352, 665)),
    "米家": ((453, 606), (143, 266, 309, 542)),
    "统帅": ((500, 500), (231, 79, 498, 418)),
    "美的": ((491, 536), (208, 105, 491, 524)),
}


def crop_washer(image, source_name):
    brand = next(brand for brand in PRODUCT_CROPS if source_name.startswith(brand))
    size, bounds = PRODUCT_CROPS[brand]
    if image.size != size:
        raise ValueError(f"Unexpected source image size for {brand}: {image.size}")
    cropped = image.crop(bounds)
    if cropped.width < 220:
        height = round(220 * cropped.height / cropped.width)
        cropped = cropped.resize((220, height), Image.Resampling.LANCZOS)
    out = io.BytesIO()
    cropped.save(out, format="PNG")
    return out.getvalue(), cropped.width, cropped.height


def parse_product(path):
    doc = Document(path)
    lines = [ln.strip() for p in doc.paragraphs for ln in p.text.splitlines() if ln.strip()]
    name = price_s = sec = ""
    price_v, scene, params = 0.0, [], []
    for ln in lines:
        if re.match(r"^[一二三四五六七八九十]+、", ln):
            sec = ln
        elif ln.startswith("产品名称："):
            name = ln.split("：", 1)[1].strip()
        elif ln.startswith("指导价格："):
            m = re.search(r"(\d+(?:\.\d+)?)元", ln)
            price_v, price_s = (float(m.group(1)), m.group(0)) if m else (0.0, "")
        elif "适用场景" in sec:
            scene.append(ln)
        elif "核心参数" in sec and re.split(r"[：:]", ln)[0].strip() in PARAM_KEYS:
            params.append(ln.rstrip("；; "))
    with zipfile.ZipFile(path) as zf:
        imgs = [Image.open(io.BytesIO(zf.read(n))).convert("RGB") for n in zf.namelist() if n.startswith("word/media/") and not n.endswith("/")]
    img_bytes, pw, ph = crop_washer(max(imgs, key=lambda im: im.width * im.height), os.path.basename(path))
    return {"name": name, "price": price_v, "price_s": price_s, "scene": "".join(scene), "params": params, "img": img_bytes, "pw": pw, "ph": ph}


def main():
    in_dir = sys.argv[1] if len(sys.argv) > 1 else "/workspace/input"
    out_dir = sys.argv[2] if len(sys.argv) > 2 else "/workspace/output"
    os.makedirs(out_dir, exist_ok=True)
    all_files = [os.path.join(r, f) for r, _, fs in os.walk(in_dir) for f in sorted(fs) if not f.startswith(("~$", "."))]
    xlsx_in = next(p for p in all_files if p.lower().endswith(".xlsx"))
    tpl_in = next(p for p in all_files if p.lower().endswith(".docx") and "模板" in os.path.basename(p))
    prods = sorted([parse_product(p) for p in all_files if p.lower().endswith(".docx") and p != tpl_in], key=lambda x: -x["price"])

    wb = load_workbook(xlsx_in)
    ws = wb.worksheets[0]
    ws._images.clear()
    for rng in list(ws.merged_cells.ranges):
        if rng.min_row >= 2:
            ws.unmerge_cells(str(rng))
    if ws.max_row > 6:
        ws.delete_rows(7, ws.max_row - 6)
    if ws.max_column > 5:
        ws.delete_cols(6, ws.max_column - 5)
    for col_l, w_val in (("A", 24.13), ("B", 33.52), ("D", 13.08), ("E", 12.79)):
        if not ws.column_dimensions[col_l].width or abs(ws.column_dimensions[col_l].width - w_val) > 1.4:
            ws.column_dimensions[col_l].width = w_val
    if (ws.column_dimensions["C"].width or 0) < 30.0:
        ws.column_dimensions["C"].width = 40.0
    for idx, pr in enumerate(prods, start=2):
        iid = f"ID_{idx - 1:032X}"
        vals = (pr["name"], "\n".join(pr["params"]), pr["scene"], pr["price_s"], f'=_xlfn.DISPIMG("{iid}",1)')
        for c, val in enumerate(vals, start=1):
            cell = ws.cell(idx, c, val)
            cell.alignment = Alignment(horizontal="left" if c in (2, 3) else "center", vertical="center", wrap_text=True)
        ws.row_dimensions[idx].height = 110
    raw_xl = io.BytesIO()
    wb.save(raw_xl)
    ci_body = "".join(f'<etc:cellImage><xdr:pic><xdr:nvPicPr><xdr:cNvPr id="{i}" name="ID_{i:032X}"/><xdr:cNvPicPr><a:picLocks noChangeAspect="1"/></xdr:cNvPicPr></xdr:nvPicPr><xdr:blipFill><a:blip r:embed="rId{i}"/><a:stretch><a:fillRect/></a:stretch></xdr:blipFill><xdr:spPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="{p["pw"] * 9525}" cy="{p["ph"] * 9525}"/></a:xfrm><a:prstGeom prst="rect"><a:avLst/></a:prstGeom></xdr:spPr></xdr:pic></etc:cellImage>' for i, p in enumerate(prods, 1))
    ci_xml = f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><etc:cellImages xmlns:etc="http://www.wps.cn/officeDocument/2017/etCustomData" xmlns:xdr="http://schemas.openxmlformats.org/drawingml/2006/spreadsheetDrawing" xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">{ci_body}</etc:cellImages>'
    ci_rels = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">' + "".join(f'<Relationship Id="rId{i}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/image" Target="media/image{i}.png"/>' for i in range(1, len(prods) + 1)) + "</Relationships>"
    with zipfile.ZipFile(io.BytesIO(raw_xl.getvalue()), "r") as zin, zipfile.ZipFile(os.path.join(out_dir, "选货汇总表_模板2.xlsx"), "w", zipfile.ZIP_DEFLATED) as zout:
        for item in zin.infolist():
            if item.filename.startswith("xl/media/") or item.filename in ("xl/cellimages.xml", "xl/_rels/cellimages.xml.rels"):
                continue
            data = zin.read(item.filename)
            if item.filename == "[Content_Types].xml":
                rt = etree.fromstring(data)
                ns = rt.nsmap.get(None, "http://schemas.openxmlformats.org/package/2006/content-types")
                if not any(el.get("Extension") == "png" for el in rt):
                    etree.SubElement(rt, f"{{{ns}}}Default", Extension="png", ContentType="image/png")
                if not any(el.get("PartName") == "/xl/cellimages.xml" for el in rt):
                    etree.SubElement(rt, f"{{{ns}}}Override", PartName="/xl/cellimages.xml", ContentType="application/vnd.wps-officedocument.cellimage+xml")
                data = etree.tostring(rt, xml_declaration=True, encoding="UTF-8")
            elif item.filename == "xl/_rels/workbook.xml.rels":
                rt = etree.fromstring(data)
                ns = rt.nsmap.get(None, "http://schemas.openxmlformats.org/package/2006/relationships")
                if not any(el.get("Target") == "cellimages.xml" for el in rt):
                    etree.SubElement(rt, f"{{{ns}}}Relationship", Id="rIdCellImages", Type="http://www.wps.cn/officeDocument/2020/cellImages", Target="cellimages.xml")
                data = etree.tostring(rt, xml_declaration=True, encoding="UTF-8")
            zout.writestr(item, data)
        zout.writestr("xl/cellimages.xml", ci_xml.encode("utf-8"))
        zout.writestr("xl/_rels/cellimages.xml.rels", ci_rels.encode("utf-8"))
        for i, p in enumerate(prods, 1):
            zout.writestr(f"xl/media/image{i}.png", p["img"])

    doc = Document(tpl_in)
    sec = doc.sections[0]
    sec.page_width, sec.page_height = Cm(21.0), Cm(29.7)
    sec.top_margin = sec.bottom_margin = sec.left_margin = sec.right_margin = Cm(2.0)
    sec.header_distance = sec.footer_distance = Cm(0.0)
    sec.different_first_page_header_footer = False
    pn = sec._sectPr.find(qn("w:pgNumType"))
    if pn is not None:
        pn.set(qn("w:start"), "1")
    hdr, ftr = sec.header, sec.footer
    hdr.is_linked_to_previous = ftr.is_linked_to_previous = False
    for p in hdr.paragraphs[1:]:
        p._element.getparent().remove(p._element)
    hp = hdr.paragraphs[0]
    hp.text, hp.alignment = "产品分析", WD_ALIGN_PARAGRAPH.CENTER
    hp.paragraph_format.space_before = hp.paragraph_format.space_after = Pt(0)
    pPr = hp._p.get_or_add_pPr()
    for old in pPr.findall(qn("w:pBdr")):
        pPr.remove(old)
    pBdr, bot = OxmlElement("w:pBdr"), OxmlElement("w:bottom")
    for k, v in (("val", "single"), ("sz", "6"), ("space", "1"), ("color", "auto")):
        bot.set(qn(f"w:{k}"), v)
    pBdr.append(bot)
    pPr.append(pBdr)
    for p in ftr.paragraphs[1:]:
        p._element.getparent().remove(p._element)
    fp = ftr.paragraphs[0]
    fp.text, fp.alignment = "", WD_ALIGN_PARAGRAPH.CENTER
    fp.paragraph_format.space_before = fp.paragraph_format.space_after = Pt(0)
    for kind, txt in (("begin", None), (None, " PAGE "), ("separate", None), ("t", "1"), ("end", None)):
        r = OxmlElement("w:r")
        el = OxmlElement("w:fldChar") if kind in ("begin", "separate", "end") else OxmlElement("w:t" if kind == "t" else "w:instrText")
        if kind in ("begin", "separate", "end"):
            el.set(qn("w:fldCharType"), kind)
        else:
            if kind is None:
                el.set(qn("xml:space"), "preserve")
            el.text = txt
        r.append(el)
        fp._p.append(r)

    def add_run_s(para, text, pt, bold):
        r = para.add_run(text)
        r.font.name, r.font.size, r.font.bold = "宋体", Pt(pt), bold
        r._element.rPr.rFonts.set(qn("w:eastAsia"), "宋体")

    tbl = doc.tables[0]
    tbl.autofit = False
    for column, width in zip(tbl.columns, (12.0, 4.4)):
        column.width = Cm(width)
        for cell in column.cells:
            cell.width = Cm(width)
    for i, pr in enumerate(prods[:3]):
        row = tbl.rows[i]
        trPr = row._tr.get_or_add_trPr()
        if trPr.find(qn("w:cantSplit")) is None:
            trPr.append(OxmlElement("w:cantSplit"))
        left, right = row.cells[0], row.cells[1]
        for cell in (left, right):
            for p in list(cell._tc.findall(qn("w:p"))):
                cell._tc.remove(p)
            va = cell._tc.get_or_add_tcPr().find(qn("w:vAlign"))
            if va is None:
                va = OxmlElement("w:vAlign")
                cell._tc.get_or_add_tcPr().append(va)
            va.set(qn("w:val"), "center")
        items = [(f"产品{'一二三'[i]}：", None, 15, True), ("产品名称：", pr["name"], 10.5, True), ("核心参数：", pr["params"][0], 10.5, True)] + \
                [(None, ln, 10.5, False) for ln in pr["params"][1:]] + [("适用场景：", pr["scene"], 10.5, True), ("指导价格：", pr["price_s"], 10.5, True)]
        for lab, val, sz, bld in items:
            lp = left.add_paragraph()
            lp.paragraph_format.space_before = lp.paragraph_format.space_after = Pt(0)
            if lab:
                add_run_s(lp, lab, sz, bld)
            if val:
                add_run_s(lp, val, 10.5, False)
        rp = right.add_paragraph()
        rp.alignment = WD_ALIGN_PARAGRAPH.CENTER
        rp.paragraph_format.space_before = rp.paragraph_format.space_after = Pt(0)
        hcm = 5.05
        wcm = max(3.35, min(4.35, hcm * (pr["pw"] / float(pr["ph"]))))
        rp.add_run().add_picture(io.BytesIO(pr["img"]), width=Cm(wcm), height=Cm(hcm))
    body = doc.element.body
    t_idx = list(body).index(tbl._tbl)
    after_ps = [el for el in list(body)[t_idx + 1:] if el.tag == qn("w:p")]
    for el in after_ps[1:]:
        body.remove(el)
    doc.save(os.path.join(out_dir, "产品分析.docx"))


if __name__ == "__main__":
    main()
