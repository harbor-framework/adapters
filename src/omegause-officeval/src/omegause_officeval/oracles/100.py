#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Add the editable registration and verification chart to the released workbook.

The supplied preview labels the axis in 台. Keep that label and use the
teaching-resource names and counts supplied in the workbook.

The transparent stack at the registration total carries its label at the
base. The separate verification series shares the same fixed value scale.
Zero series overlap keeps the two columns adjacent in the Linux renderer.
"""

import math
import os
import posixpath
import re
import sys
import zipfile

import openpyxl
from lxml import etree as ET

NS_C = "http://schemas.openxmlformats.org/drawingml/2006/chart"
NS_A = "http://schemas.openxmlformats.org/drawingml/2006/main"
NS_R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
NS_XDR = "http://schemas.openxmlformats.org/drawingml/2006/spreadsheetDrawing"
NS_S = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
NS_REL = "http://schemas.openxmlformats.org/package/2006/relationships"
NS_CT = "http://schemas.openxmlformats.org/package/2006/content-types"
_AFTER_DRAWING = {
    "legacyDrawing", "legacyDrawingHF", "drawingHF", "picture",
    "oleObjects", "controls", "webPublishItems", "tableParts", "extLst",
}


def _resolve_paths(argv):
    in_arg = argv[1] if len(argv) > 1 else "/workspace/input"
    out_arg = argv[2] if len(argv) > 2 else "/workspace/output"
    if os.path.isdir(in_arg):
        pref = os.path.join(in_arg, "工作簿1.xlsx")
        if os.path.isfile(pref):
            in_xlsx = pref
        else:
            cands = sorted(f for f in os.listdir(in_arg) if not f.startswith("~$") and f.lower().endswith(".xlsx"))
            in_xlsx = os.path.join(in_arg, cands[0])
    else:
        in_xlsx = in_arg
    if out_arg.lower().endswith(".xlsx") and not os.path.isdir(out_arg):
        os.makedirs(os.path.dirname(os.path.abspath(out_arg)), exist_ok=True)
        out_xlsx = out_arg
    else:
        os.makedirs(out_arg, exist_ok=True)
        out_xlsx = os.path.join(out_arg, os.path.basename(in_xlsx))
    return in_xlsx, out_xlsx


def _add_title(parent, text, sz, bold, rot=None):
    title = ET.SubElement(parent, f"{{{NS_C}}}title")
    rich = ET.SubElement(ET.SubElement(title, f"{{{NS_C}}}tx"), f"{{{NS_C}}}rich")
    bpr = ET.SubElement(rich, f"{{{NS_A}}}bodyPr")
    if rot is not None:
        bpr.set("rot", str(rot))
        bpr.set("vert", "horz")
    ET.SubElement(rich, f"{{{NS_A}}}lstStyle")
    p = ET.SubElement(rich, f"{{{NS_A}}}p")
    ET.SubElement(ET.SubElement(p, f"{{{NS_A}}}pPr"), f"{{{NS_A}}}defRPr", sz=str(sz), b="1" if bold else "0")
    r = ET.SubElement(p, f"{{{NS_A}}}r")
    rpr = ET.SubElement(r, f"{{{NS_A}}}rPr", lang="zh-CN", sz=str(sz), b="1" if bold else "0")
    ET.SubElement(ET.SubElement(rpr, f"{{{NS_A}}}solidFill"), f"{{{NS_A}}}srgbClr", val="1F2933")
    ET.SubElement(r, f"{{{NS_A}}}t").text = text
    ET.SubElement(title, f"{{{NS_C}}}overlay", val="0")


def _str_ref(holder, formula, vals):
    sref = ET.SubElement(holder, f"{{{NS_C}}}strRef")
    ET.SubElement(sref, f"{{{NS_C}}}f").text = formula
    cache = ET.SubElement(sref, f"{{{NS_C}}}strCache")
    ET.SubElement(cache, f"{{{NS_C}}}ptCount", val=str(len(vals)))
    for i, v in enumerate(vals):
        ET.SubElement(ET.SubElement(cache, f"{{{NS_C}}}pt", idx=str(i)), f"{{{NS_C}}}v").text = str(v)


def _add_series(bc, idx, name, name_ref, cat_ref, cats, val_ref, vals, fill_hex, lbl_pos, lbl_clr):
    ser = ET.SubElement(bc, f"{{{NS_C}}}ser")
    ET.SubElement(ser, f"{{{NS_C}}}idx", val=str(idx))
    ET.SubElement(ser, f"{{{NS_C}}}order", val=str(idx))
    _str_ref(ET.SubElement(ser, f"{{{NS_C}}}tx"), name_ref, [name])
    sp = ET.SubElement(ser, f"{{{NS_C}}}spPr")
    if fill_hex == "none":
        ET.SubElement(sp, f"{{{NS_A}}}noFill")
        ET.SubElement(ET.SubElement(sp, f"{{{NS_A}}}ln"), f"{{{NS_A}}}noFill")
    else:
        ET.SubElement(ET.SubElement(sp, f"{{{NS_A}}}solidFill"), f"{{{NS_A}}}srgbClr", val=fill_hex)
    ET.SubElement(ser, f"{{{NS_C}}}invertIfNegative", val="0")
    dl = ET.SubElement(ser, f"{{{NS_C}}}dLbls")
    if lbl_pos:
        txp = ET.SubElement(dl, f"{{{NS_C}}}txPr")
        ET.SubElement(txp, f"{{{NS_A}}}bodyPr")
        ET.SubElement(txp, f"{{{NS_A}}}lstStyle")
        p = ET.SubElement(txp, f"{{{NS_A}}}p")
        drp = ET.SubElement(ET.SubElement(p, f"{{{NS_A}}}pPr"), f"{{{NS_A}}}defRPr", sz="900", b="1")
        ET.SubElement(ET.SubElement(drp, f"{{{NS_A}}}solidFill"), f"{{{NS_A}}}srgbClr", val=lbl_clr)
        ET.SubElement(p, f"{{{NS_A}}}endParaRPr", lang="zh-CN")
        ET.SubElement(dl, f"{{{NS_C}}}dLblPos", val=lbl_pos)
    for tag, flag in (("showLegendKey", "0"), ("showVal", "1" if lbl_pos else "0"),
                      ("showCatName", "0"), ("showSerName", "0"), ("showPercent", "0"), ("showBubbleSize", "0")):
        ET.SubElement(dl, f"{{{NS_C}}}{tag}", val=flag)
    _str_ref(ET.SubElement(ser, f"{{{NS_C}}}cat"), cat_ref, cats)
    nref = ET.SubElement(ET.SubElement(ser, f"{{{NS_C}}}val"), f"{{{NS_C}}}numRef")
    ET.SubElement(nref, f"{{{NS_C}}}f").text = val_ref
    ncache = ET.SubElement(nref, f"{{{NS_C}}}numCache")
    ET.SubElement(ncache, f"{{{NS_C}}}formatCode").text = "General"
    ET.SubElement(ncache, f"{{{NS_C}}}ptCount", val=str(len(vals)))
    for i, v in enumerate(vals):
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            fv = float(v)
            ET.SubElement(ET.SubElement(ncache, f"{{{NS_C}}}pt", idx=str(i)), f"{{{NS_C}}}v").text = (
                str(int(fv)) if fv.is_integer() else str(fv)
            )


def _build_chart_xml(sref, headers, cats, cols, y_max):
    root = ET.Element(f"{{{NS_C}}}chartSpace", nsmap={"c": NS_C, "a": NS_A, "r": NS_R})
    ET.SubElement(root, f"{{{NS_C}}}roundedCorners", val="0")
    chart = ET.SubElement(root, f"{{{NS_C}}}chart")
    _add_title(chart, "教学资源登记数量（综管科+服务科）与核验数量对比", 1300, True)
    ET.SubElement(chart, f"{{{NS_C}}}autoTitleDeleted", val="0")
    pa = ET.SubElement(chart, f"{{{NS_C}}}plotArea")
    ET.SubElement(pa, f"{{{NS_C}}}layout")
    cat_ref = f"{sref}!$H$3:$H$7"

    for grouping, gap, ovl, ax_pair, specs in (
        ("stacked", "300", "0", ("100", "200"), [
            (0, "I", "408CE9", "ctr", "FFFFFF"),
            (1, "J", "29B589", "ctr", "FFFFFF"),
            (2, "K", "none", "inBase", "1F2933"),
        ]),
        ("clustered", "76", "0", ("300", "400"), [
            (3, "L", "F98124", "outEnd", "1F2933"),
        ]),
    ):
        bc = ET.SubElement(pa, f"{{{NS_C}}}barChart")
        ET.SubElement(bc, f"{{{NS_C}}}barDir", val="col")
        ET.SubElement(bc, f"{{{NS_C}}}grouping", val=grouping)
        ET.SubElement(bc, f"{{{NS_C}}}varyColors", val="0")
        for idx, col, fill_hex, lpos, lclr in specs:
            _add_series(bc, idx, headers[col], f"{sref}!${col}$2", cat_ref, cats,
                        f"{sref}!${col}$3:${col}$7", cols[col], fill_hex, lpos, lclr)
        ET.SubElement(bc, f"{{{NS_C}}}gapWidth", val=gap)
        ET.SubElement(bc, f"{{{NS_C}}}overlap", val=ovl)
        for aid in ax_pair:
            ET.SubElement(bc, f"{{{NS_C}}}axId", val=aid)

    for cid, vid, cdel, cpos, tlpos, vpos, vcross, show_grid, vtitle in (
        ("100", "200", "0", "b", "nextTo", "l", "autoZero", True, "数量（台）"),
        ("300", "400", "1", "t", "none", "r", "max", False, None),
    ):
        cax = ET.SubElement(pa, f"{{{NS_C}}}catAx")
        ET.SubElement(cax, f"{{{NS_C}}}axId", val=cid)
        ET.SubElement(ET.SubElement(cax, f"{{{NS_C}}}scaling"), f"{{{NS_C}}}orientation", val="minMax")
        ET.SubElement(cax, f"{{{NS_C}}}delete", val=cdel)
        ET.SubElement(cax, f"{{{NS_C}}}axPos", val=cpos)
        ET.SubElement(cax, f"{{{NS_C}}}majorTickMark", val="none")
        ET.SubElement(cax, f"{{{NS_C}}}minorTickMark", val="none")
        ET.SubElement(cax, f"{{{NS_C}}}tickLblPos", val=tlpos)
        ET.SubElement(cax, f"{{{NS_C}}}crossAx", val=vid)
        ET.SubElement(cax, f"{{{NS_C}}}crosses", val="autoZero")
        ET.SubElement(cax, f"{{{NS_C}}}auto", val="1")
        ET.SubElement(cax, f"{{{NS_C}}}lblAlgn", val="ctr")
        ET.SubElement(cax, f"{{{NS_C}}}lblOffset", val="100")

        vax = ET.SubElement(pa, f"{{{NS_C}}}valAx")
        ET.SubElement(vax, f"{{{NS_C}}}axId", val=vid)
        vsc = ET.SubElement(vax, f"{{{NS_C}}}scaling")
        ET.SubElement(vsc, f"{{{NS_C}}}orientation", val="minMax")
        ET.SubElement(vsc, f"{{{NS_C}}}max", val=str(y_max))
        ET.SubElement(vsc, f"{{{NS_C}}}min", val="0")
        ET.SubElement(vax, f"{{{NS_C}}}delete", val=cdel)
        ET.SubElement(vax, f"{{{NS_C}}}axPos", val=vpos)
        if show_grid:
            gln = ET.SubElement(ET.SubElement(ET.SubElement(vax, f"{{{NS_C}}}majorGridlines"), f"{{{NS_C}}}spPr"),
                                f"{{{NS_A}}}ln", w="9525")
            ET.SubElement(ET.SubElement(gln, f"{{{NS_A}}}solidFill"), f"{{{NS_A}}}srgbClr", val="D9D9D9")
        if vtitle:
            _add_title(vax, vtitle, 1000, False, rot=-5400000)
        ET.SubElement(vax, f"{{{NS_C}}}numFmt", formatCode="0", sourceLinked="0")
        ET.SubElement(vax, f"{{{NS_C}}}majorTickMark", val="none")
        ET.SubElement(vax, f"{{{NS_C}}}minorTickMark", val="none")
        ET.SubElement(vax, f"{{{NS_C}}}tickLblPos", val=tlpos)
        ET.SubElement(vax, f"{{{NS_C}}}crossAx", val=cid)
        ET.SubElement(vax, f"{{{NS_C}}}crosses", val=vcross)
        ET.SubElement(vax, f"{{{NS_C}}}crossBetween", val="between")
        ET.SubElement(vax, f"{{{NS_C}}}majorUnit", val="10")

    lg = ET.SubElement(chart, f"{{{NS_C}}}legend")
    ET.SubElement(lg, f"{{{NS_C}}}legendPos", val="t")
    for del_idx in (2,):
        le = ET.SubElement(lg, f"{{{NS_C}}}legendEntry")
        ET.SubElement(le, f"{{{NS_C}}}idx", val=str(del_idx))
        ET.SubElement(le, f"{{{NS_C}}}delete", val="1")
    ET.SubElement(lg, f"{{{NS_C}}}overlay", val="0")
    ET.SubElement(chart, f"{{{NS_C}}}plotVisOnly", val="1")
    ET.SubElement(chart, f"{{{NS_C}}}dispBlanksAs", val="gap")
    csp = ET.SubElement(root, f"{{{NS_C}}}spPr")
    ET.SubElement(ET.SubElement(csp, f"{{{NS_A}}}solidFill"), f"{{{NS_A}}}srgbClr", val="FFFFFF")
    ET.SubElement(ET.SubElement(ET.SubElement(csp, f"{{{NS_A}}}ln", w="9525"), f"{{{NS_A}}}solidFill"),
                  f"{{{NS_A}}}srgbClr", val="D0D7DE")
    return ET.tostring(root, xml_declaration=True, encoding="UTF-8", standalone=True)


def main():
    in_xlsx, out_xlsx = _resolve_paths(sys.argv)
    wb = openpyxl.load_workbook(in_xlsx, data_only=True)
    ws = wb["Sheet1"] if "Sheet1" in wb.sheetnames else wb.worksheets[0]
    ws_title = ws.title
    sref = ws_title if re.fullmatch(r"[A-Za-z0-9_\u4e00-\u9fff]+", ws_title) else f"'{ws_title}'"
    cats = [str(ws[f"H{r}"].value).strip() for r in range(3, 8)]
    cols = {c: [ws[f"{c}{r}"].value for r in range(3, 8)] for c in "IJKL"}
    headers = {c: str(ws[f"{c}2"].value or "").strip() for c in "IJKL"}
    max_row = max((cell.row for row in ws.iter_rows() for cell in row if cell.value is not None), default=17)
    wb.close()

    r_from = max(18, max_row + 1)
    nums = [float(v) for c in ("K", "L") for v in cols[c] if isinstance(v, (int, float))]
    y_max = max(40, int(math.ceil((max(nums) + 5.0) / 10.0) * 10))
    chart_bytes = _build_chart_xml(sref, headers, cats, cols, y_max)

    with zipfile.ZipFile(in_xlsx, "r") as zin:
        entries = {n: zin.read(n) for n in zin.namelist()}

    wb_xml = ET.fromstring(entries["xl/workbook.xml"])
    wb_rels = ET.fromstring(entries["xl/_rels/workbook.xml.rels"])
    rmap = {
        r.get("Id"): (r.get("Target").lstrip("/") if r.get("Target", "").startswith("/")
                      else posixpath.normpath(posixpath.join("xl", r.get("Target", ""))))
        for r in wb_rels
    }
    sheet_part = next(
        (rmap[sh.get(f"{{{NS_R}}}id")] for sh in wb_xml.findall(f".//{{{NS_S}}}sheet") if sh.get("name") == ws_title),
        "xl/worksheets/sheet1.xml",
    )
    sheet_rels_part = posixpath.join(posixpath.dirname(sheet_part), "_rels", posixpath.basename(sheet_part) + ".rels")
    ws_root = ET.fromstring(entries[sheet_part])

    c_idx = 1
    while f"xl/charts/chart{c_idx}.xml" in entries:
        c_idx += 1
    chart_part = f"xl/charts/chart{c_idx}.xml"
    entries[chart_part] = chart_bytes

    srels = (ET.fromstring(entries[sheet_rels_part]) if sheet_rels_part in entries
             else ET.Element(f"{{{NS_REL}}}Relationships", nsmap={None: NS_REL}))
    dr_el = ws_root.find(f"{{{NS_S}}}drawing")
    if dr_el is None:
        d_idx = 1
        while f"xl/drawings/drawing{d_idx}.xml" in entries:
            d_idx += 1
        drawing_part = f"xl/drawings/drawing{d_idx}.xml"
        rid = f"rId{max([0] + [int(r.get('Id', '0')[3:]) for r in srels if (r.get('Id') or '').startswith('rId') and r.get('Id')[3:].isdigit()]) + 1}"
        ET.SubElement(srels, f"{{{NS_REL}}}Relationship", Id=rid,
                      Type=f"{NS_R}/drawing", Target=posixpath.relpath(drawing_part, posixpath.dirname(sheet_part)))
        entries[sheet_rels_part] = ET.tostring(srels, xml_declaration=True, encoding="UTF-8", standalone=True)
        new_dr = ET.Element(f"{{{NS_S}}}drawing", nsmap={"r": NS_R})
        new_dr.set(f"{{{NS_R}}}id", rid)
        ins_at = next((i for i, ch in enumerate(ws_root) if ch.tag.split("}")[-1] in _AFTER_DRAWING), len(ws_root))
        ws_root.insert(ins_at, new_dr)
        entries[sheet_part] = ET.tostring(ws_root, xml_declaration=True, encoding="UTF-8", standalone=True)
        ws_dr = ET.Element(f"{{{NS_XDR}}}wsDr", nsmap={"xdr": NS_XDR, "a": NS_A})
        drels = ET.Element(f"{{{NS_REL}}}Relationships", nsmap={None: NS_REL})
    else:
        dr_rid = dr_el.get(f"{{{NS_R}}}id")
        tgt = next(r.get("Target") for r in srels if r.get("Id") == dr_rid)
        drawing_part = tgt.lstrip("/") if tgt.startswith("/") else posixpath.normpath(posixpath.join(posixpath.dirname(sheet_part), tgt))
        ws_dr = ET.fromstring(entries[drawing_part])
        drels_part = posixpath.join(posixpath.dirname(drawing_part), "_rels", posixpath.basename(drawing_part) + ".rels")
        drels = (ET.fromstring(entries[drels_part]) if drels_part in entries
                 else ET.Element(f"{{{NS_REL}}}Relationships", nsmap={None: NS_REL}))

    drels_part = posixpath.join(posixpath.dirname(drawing_part), "_rels", posixpath.basename(drawing_part) + ".rels")
    c_rid = f"rId{max([0] + [int(r.get('Id', '0')[3:]) for r in drels if (r.get('Id') or '').startswith('rId') and r.get('Id')[3:].isdigit()]) + 1}"
    ET.SubElement(drels, f"{{{NS_REL}}}Relationship", Id=c_rid,
                  Type=f"{NS_R}/chart", Target=posixpath.relpath(chart_part, posixpath.dirname(drawing_part)))
    entries[drels_part] = ET.tostring(drels, xml_declaration=True, encoding="UTF-8", standalone=True)

    anc = ET.SubElement(ws_dr, f"{{{NS_XDR}}}twoCellAnchor")
    for tag, row_i, col_i in (("from", r_from, 0), ("to", r_from + 22, 12)):
        p = ET.SubElement(anc, f"{{{NS_XDR}}}{tag}")
        for sub, val in (("col", col_i), ("colOff", 0), ("row", row_i), ("rowOff", 0)):
            ET.SubElement(p, f"{{{NS_XDR}}}{sub}").text = str(val)
    gf = ET.SubElement(anc, f"{{{NS_XDR}}}graphicFrame", macro="")
    nv = ET.SubElement(gf, f"{{{NS_XDR}}}nvGraphicFramePr")
    next_obj = max([1] + [int(e.get("id", 0)) for e in ws_dr.findall(f".//{{{NS_XDR}}}cNvPr") if (e.get("id") or "").isdigit()]) + 1
    ET.SubElement(nv, f"{{{NS_XDR}}}cNvPr", id=str(next_obj), name=f"Chart {c_idx}")
    ET.SubElement(nv, f"{{{NS_XDR}}}cNvGraphicFramePr")
    xfrm = ET.SubElement(gf, f"{{{NS_XDR}}}xfrm")
    ET.SubElement(xfrm, f"{{{NS_A}}}off", x="0", y="0")
    ET.SubElement(xfrm, f"{{{NS_A}}}ext", cx="0", cy="0")
    gd = ET.SubElement(ET.SubElement(gf, f"{{{NS_A}}}graphic"), f"{{{NS_A}}}graphicData", uri=NS_C)
    ch_ref = ET.SubElement(gd, f"{{{NS_C}}}chart", nsmap={"c": NS_C, "r": NS_R})
    ch_ref.set(f"{{{NS_R}}}id", c_rid)
    ET.SubElement(anc, f"{{{NS_XDR}}}clientData")
    entries[drawing_part] = ET.tostring(ws_dr, xml_declaration=True, encoding="UTF-8", standalone=True)

    ct_root = ET.fromstring(entries["[Content_Types].xml"])
    declared = {(el.get("PartName") or "").lstrip("/") for el in ct_root}
    for part, ctype in (
        (drawing_part, "application/vnd.openxmlformats-officedocument.drawing+xml"),
        (chart_part, "application/vnd.openxmlformats-officedocument.drawingml.chart+xml"),
    ):
        if part not in declared:
            ET.SubElement(ct_root, f"{{{NS_CT}}}Override", PartName="/" + part, ContentType=ctype)
    entries["[Content_Types].xml"] = ET.tostring(ct_root, xml_declaration=True, encoding="UTF-8", standalone=True)

    with zipfile.ZipFile(out_xlsx, "w", zipfile.ZIP_DEFLATED) as zout:
        for name, data in entries.items():
            zout.writestr(name, data)
    openpyxl.load_workbook(out_xlsx).close()


if __name__ == "__main__":
    main()
