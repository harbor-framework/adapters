"""Draw the survey quadrant chart with a point for each dimension and axes crossing at the means."""

import math
import os
import posixpath
import re
import sys
import zipfile
from decimal import ROUND_HALF_UP, Decimal

import openpyxl
from lxml import etree as ET

NS_C = "http://schemas.openxmlformats.org/drawingml/2006/chart"
NS_A = "http://schemas.openxmlformats.org/drawingml/2006/main"
NS_R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
NS_XDR = "http://schemas.openxmlformats.org/drawingml/2006/spreadsheetDrawing"
NS_SS = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
NS_REL = "http://schemas.openxmlformats.org/package/2006/relationships"
NS_CT = "http://schemas.openxmlformats.org/package/2006/content-types"
AFTER_DRAWING = {
    "legacyDrawing",
    "legacyDrawingHF",
    "drawingHF",
    "picture",
    "oleObjects",
    "controls",
    "webPublishItems",
    "tableParts",
    "extLst",
}


def xml_bytes(root):
    return ET.tostring(root, xml_declaration=True, encoding="UTF-8", standalone=True)


def add_rich(parent, tag, text=None, bold=False, rot=None):
    el = ET.SubElement(parent, f"{{{NS_C}}}{tag}")
    bpr = ET.SubElement(el, f"{{{NS_A}}}bodyPr")
    if rot is not None:
        bpr.set("rot", str(rot))
        bpr.set("vert", "horz")
    ET.SubElement(el, f"{{{NS_A}}}lstStyle")
    p = ET.SubElement(el, f"{{{NS_A}}}p")
    rpr = ET.SubElement(
        ET.SubElement(p, f"{{{NS_A}}}pPr"),
        f"{{{NS_A}}}defRPr",
        sz="900",
        b="1" if bold else "0",
    )
    ET.SubElement(
        ET.SubElement(rpr, f"{{{NS_A}}}solidFill"), f"{{{NS_A}}}srgbClr", val="263238"
    )
    ET.SubElement(rpr, f"{{{NS_A}}}latin", typeface="Times New Roman")
    ET.SubElement(rpr, f"{{{NS_A}}}ea", typeface="宋体")
    if text is not None:
        r = ET.SubElement(p, f"{{{NS_A}}}r")
        rr = ET.SubElement(
            r, f"{{{NS_A}}}rPr", lang="zh-CN", sz="900", b="1" if bold else "0"
        )
        ET.SubElement(
            ET.SubElement(rr, f"{{{NS_A}}}solidFill"),
            f"{{{NS_A}}}srgbClr",
            val="263238",
        )
        ET.SubElement(rr, f"{{{NS_A}}}latin", typeface="Times New Roman")
        ET.SubElement(rr, f"{{{NS_A}}}ea", typeface="宋体")
        ET.SubElement(r, f"{{{NS_A}}}t").text = text
    return el


def add_val_ax(pa, ax_id, pos, lo, hi, title_txt, cross_ax, crosses_at, rot=None):
    ax = ET.SubElement(pa, f"{{{NS_C}}}valAx")
    ET.SubElement(ax, f"{{{NS_C}}}axId", val=str(ax_id))
    sc = ET.SubElement(ax, f"{{{NS_C}}}scaling")
    ET.SubElement(sc, f"{{{NS_C}}}orientation", val="minMax")
    ET.SubElement(sc, f"{{{NS_C}}}max", val=str(hi))
    ET.SubElement(sc, f"{{{NS_C}}}min", val=str(lo))
    ET.SubElement(ax, f"{{{NS_C}}}delete", val="0")
    ET.SubElement(ax, f"{{{NS_C}}}axPos", val=pos)
    t_el = ET.SubElement(ax, f"{{{NS_C}}}title")
    add_rich(ET.SubElement(t_el, f"{{{NS_C}}}tx"), "rich", title_txt, rot=rot)
    ET.SubElement(t_el, f"{{{NS_C}}}overlay", val="0")
    ET.SubElement(ax, f"{{{NS_C}}}numFmt", formatCode="0.00", sourceLinked="0")
    ET.SubElement(ax, f"{{{NS_C}}}majorTickMark", val="out")
    ET.SubElement(ax, f"{{{NS_C}}}minorTickMark", val="none")
    ET.SubElement(ax, f"{{{NS_C}}}tickLblPos", val="low")
    sp = ET.SubElement(ax, f"{{{NS_C}}}spPr")
    ET.SubElement(sp, f"{{{NS_A}}}noFill")
    ln = ET.SubElement(sp, f"{{{NS_A}}}ln", w="9525")
    ET.SubElement(
        ET.SubElement(ln, f"{{{NS_A}}}solidFill"), f"{{{NS_A}}}srgbClr", val="595959"
    )
    add_rich(ax, "txPr")
    ET.SubElement(ax, f"{{{NS_C}}}crossAx", val=str(cross_ax))
    ET.SubElement(ax, f"{{{NS_C}}}crossesAt", val=f"{crosses_at:.2f}")
    ET.SubElement(ax, f"{{{NS_C}}}crossBetween", val="midCat")
    ET.SubElement(ax, f"{{{NS_C}}}majorUnit", val="0.1")


def build_chart_xml(sheet_prefix, end_row, dims, xs, ys, ref_x, ref_y):
    x_lo = round(math.floor((min(xs) - 0.05) * 20) / 20, 2)
    x_hi = round(math.ceil((max(xs) + 0.05) * 20) / 20, 2)
    y_lo = round(math.floor((min(ys) - 0.05) * 10) / 10, 2)
    y_hi = round(math.ceil((max(ys) + 0.05) * 10) / 10, 2)
    cs = ET.Element(f"{{{NS_C}}}chartSpace", nsmap={"c": NS_C, "a": NS_A, "r": NS_R})
    ET.SubElement(cs, f"{{{NS_C}}}lang", val="zh-CN")
    ET.SubElement(cs, f"{{{NS_C}}}roundedCorners", val="0")
    ch = ET.SubElement(cs, f"{{{NS_C}}}chart")
    t_el = ET.SubElement(ch, f"{{{NS_C}}}title")
    add_rich(
        ET.SubElement(t_el, f"{{{NS_C}}}tx"), "rich", "重要性-满意度象限图", bold=True
    )
    ET.SubElement(t_el, f"{{{NS_C}}}overlay", val="0")
    ET.SubElement(ch, f"{{{NS_C}}}autoTitleDeleted", val="0")
    pa = ET.SubElement(ch, f"{{{NS_C}}}plotArea")
    ET.SubElement(pa, f"{{{NS_C}}}layout")
    sc = ET.SubElement(pa, f"{{{NS_C}}}scatterChart")
    ET.SubElement(sc, f"{{{NS_C}}}scatterStyle", val="marker")
    ET.SubElement(sc, f"{{{NS_C}}}varyColors", val="0")
    ser = ET.SubElement(sc, f"{{{NS_C}}}ser")
    ET.SubElement(ser, f"{{{NS_C}}}idx", val="0")
    ET.SubElement(ser, f"{{{NS_C}}}order", val="0")
    ET.SubElement(
        ET.SubElement(ET.SubElement(ser, f"{{{NS_C}}}spPr"), f"{{{NS_A}}}ln"),
        f"{{{NS_A}}}noFill",
    )
    mk = ET.SubElement(ser, f"{{{NS_C}}}marker")
    ET.SubElement(mk, f"{{{NS_C}}}symbol", val="circle")
    ET.SubElement(mk, f"{{{NS_C}}}size", val="6")
    msp = ET.SubElement(mk, f"{{{NS_C}}}spPr")
    ET.SubElement(
        ET.SubElement(msp, f"{{{NS_A}}}solidFill"), f"{{{NS_A}}}srgbClr", val="315E72"
    )
    ET.SubElement(
        ET.SubElement(
            ET.SubElement(msp, f"{{{NS_A}}}ln", w="9525"), f"{{{NS_A}}}solidFill"
        ),
        f"{{{NS_A}}}srgbClr",
        val="315E72",
    )
    dlbls = ET.SubElement(ser, f"{{{NS_C}}}dLbls")
    # Keep the points nearest the two mean lines clear of those lines and one another.
    positions = {"Q6": "r", "Q7": "b", "Q10": "l", "Q20": "r", "Q21": "l", "Q23": "r"}
    for i, nm in enumerate(dims):
        dists = [
            (
                ((xs[i] - xs[j]) / (x_hi - x_lo)) ** 2
                + ((ys[i] - ys[j]) / (y_hi - y_lo)) ** 2,
                j,
            )
            for j in range(len(dims))
            if j != i
        ]
        d2, j = min(dists)
        dx, dy = (xs[i] - xs[j]) / (x_hi - x_lo), (ys[i] - ys[j]) / (y_hi - y_lo)
        pos = (
            "t"
            if d2 > 0.015
            else (
                ("r" if dx >= 0 else "l")
                if abs(dx) >= abs(dy)
                else ("t" if dy >= 0 else "b")
            )
        )
        pos = positions.get(re.match(r"Q[0-9]+", nm).group(), pos)
        dl = ET.SubElement(dlbls, f"{{{NS_C}}}dLbl")
        ET.SubElement(dl, f"{{{NS_C}}}idx", val=str(i))
        add_rich(ET.SubElement(dl, f"{{{NS_C}}}tx"), "rich", nm)
        ET.SubElement(dl, f"{{{NS_C}}}dLblPos", val=pos)
        for flg in (
            "showLegendKey",
            "showVal",
            "showCatName",
            "showSerName",
            "showPercent",
            "showBubbleSize",
        ):
            ET.SubElement(dl, f"{{{NS_C}}}{flg}", val="0")
    add_rich(dlbls, "txPr")
    ET.SubElement(dlbls, f"{{{NS_C}}}dLblPos", val="t")
    for flg in (
        "showLegendKey",
        "showVal",
        "showCatName",
        "showSerName",
        "showPercent",
        "showBubbleSize",
        "showLeaderLines",
    ):
        ET.SubElement(dlbls, f"{{{NS_C}}}{flg}", val="0")
    for tag, col, vals in (("xVal", "C", xs), ("yVal", "B", ys)):
        nr = ET.SubElement(ET.SubElement(ser, f"{{{NS_C}}}{tag}"), f"{{{NS_C}}}numRef")
        ET.SubElement(
            nr, f"{{{NS_C}}}f"
        ).text = f"{sheet_prefix}!${col}$2:${col}${end_row}"
        nc = ET.SubElement(nr, f"{{{NS_C}}}numCache")
        ET.SubElement(nc, f"{{{NS_C}}}formatCode").text = "0.00"
        ET.SubElement(nc, f"{{{NS_C}}}ptCount", val=str(len(vals)))
        for idx, v in enumerate(vals):
            ET.SubElement(
                ET.SubElement(nc, f"{{{NS_C}}}pt", idx=str(idx)), f"{{{NS_C}}}v"
            ).text = str(v)
    ET.SubElement(ser, f"{{{NS_C}}}smooth", val="0")
    ET.SubElement(sc, f"{{{NS_C}}}axId", val="1001")
    ET.SubElement(sc, f"{{{NS_C}}}axId", val="1002")
    add_val_ax(pa, 1001, "b", x_lo, x_hi, "体验均值（分）", 1002, ref_y)
    add_val_ax(pa, 1002, "l", y_lo, y_hi, "关注度均值（分）", 1001, ref_x, rot=-5400000)
    psp = ET.SubElement(pa, f"{{{NS_C}}}spPr")
    ET.SubElement(psp, f"{{{NS_A}}}noFill")
    ET.SubElement(ET.SubElement(psp, f"{{{NS_A}}}ln"), f"{{{NS_A}}}noFill")
    ET.SubElement(ch, f"{{{NS_C}}}plotVisOnly", val="1")
    ET.SubElement(ch, f"{{{NS_C}}}dispBlanksAs", val="gap")
    ET.SubElement(ch, f"{{{NS_C}}}showDLblsOverMax", val="0")
    add_rich(cs, "txPr")
    return xml_bytes(cs)


def build_drawing_xml():
    dr = ET.Element(
        f"{{{NS_XDR}}}wsDr", nsmap={"xdr": NS_XDR, "a": NS_A, "r": NS_R, "c": NS_C}
    )
    anc = ET.SubElement(dr, f"{{{NS_XDR}}}twoCellAnchor")
    for tag, col, row in (("from", 4, 0), ("to", 20, 37)):
        mk = ET.SubElement(anc, f"{{{NS_XDR}}}{tag}")
        for k, v in (("col", col), ("colOff", 0), ("row", row), ("rowOff", 0)):
            ET.SubElement(mk, f"{{{NS_XDR}}}{k}").text = str(v)
    gf = ET.SubElement(anc, f"{{{NS_XDR}}}graphicFrame", macro="")
    nv = ET.SubElement(gf, f"{{{NS_XDR}}}nvGraphicFramePr")
    ET.SubElement(nv, f"{{{NS_XDR}}}cNvPr", id="2", name="Chart 1")
    ET.SubElement(nv, f"{{{NS_XDR}}}cNvGraphicFramePr")
    xf = ET.SubElement(gf, f"{{{NS_XDR}}}xfrm")
    ET.SubElement(xf, f"{{{NS_A}}}off", x="0", y="0")
    ET.SubElement(xf, f"{{{NS_A}}}ext", cx="0", cy="0")
    gd = ET.SubElement(
        ET.SubElement(gf, f"{{{NS_A}}}graphic"), f"{{{NS_A}}}graphicData", uri=NS_C
    )
    ET.SubElement(gd, f"{{{NS_C}}}chart", {f"{{{NS_R}}}id": "rId1"})
    ET.SubElement(anc, f"{{{NS_XDR}}}clientData")
    return xml_bytes(dr)


def main():
    in_arg = sys.argv[1] if len(sys.argv) > 1 else "/workspace/input"
    out_arg = sys.argv[2] if len(sys.argv) > 2 else "/workspace/output"
    if os.path.isdir(in_arg):
        pref = os.path.join(in_arg, "满意度调查.xlsx")
        cands = sorted(
            f
            for f in os.listdir(in_arg)
            if f.lower().endswith((".xlsx", ".xlsm")) and not f.startswith(("~", "."))
        )
        in_path = pref if os.path.isfile(pref) else os.path.join(in_arg, cands[0])
    else:
        in_path = in_arg
    out_path = (
        out_arg
        if out_arg.lower().endswith((".xlsx", ".xlsm")) and not os.path.isdir(out_arg)
        else os.path.join(out_arg, os.path.basename(in_path))
    )
    os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)

    wbv = openpyxl.load_workbook(in_path, data_only=True)
    ws = next(
        (s for s in wbv.worksheets if s.cell(1, 1).value == "评估维度"),
        wbv.worksheets[0],
    )
    dims, ys, xs, r = [], [], [], 2
    while ws.cell(r, 1).value and str(ws.cell(r, 1).value).strip() != "综合均值":
        dims.append(str(ws.cell(r, 1).value).strip())
        ys.append(float(ws.cell(r, 2).value))
        xs.append(float(ws.cell(r, 3).value))
        r += 1
    end_row = r - 1
    raw_y = (
        ws.cell(r, 2).value if ws.cell(r, 2).value is not None else sum(ys) / len(ys)
    )
    raw_x = (
        ws.cell(r, 3).value if ws.cell(r, 3).value is not None else sum(xs) / len(xs)
    )
    ref_y = float(Decimal(str(raw_y)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))
    ref_x = float(Decimal(str(raw_x)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))
    sheet_prefix = (
        f"'{ws.title.replace(chr(39), chr(39) * 2)}'"
        if re.search(r"[^A-Za-z0-9_\u4e00-\u9fff]", ws.title)
        else ws.title
    )
    wbv.close()

    with zipfile.ZipFile(in_path, "r") as zin:
        orig = {n: zin.read(n) for n in zin.namelist()}
    ci = {n.lower(): n for n in orig}
    ET.register_namespace("r", NS_R)
    wb_xml = ET.fromstring(orig[ci["xl/workbook.xml"]])
    wb_rels = {
        el.get("Id"): el.get("Target")
        for el in ET.fromstring(orig[ci["xl/_rels/workbook.xml.rels"]])
    }
    sh_rid = next(
        el.get(f"{{{NS_R}}}id")
        for el in wb_xml.findall(f".//{{{NS_SS}}}sheet")
        if el.get("name") == ws.title
    )
    tgt = wb_rels[sh_rid]
    sh_path = ci.get(
        (
            tgt.lstrip("/")
            if tgt.startswith("/")
            else posixpath.normpath(posixpath.join("xl", tgt))
        ).lower()
    )
    s_dir, s_base = posixpath.split(sh_path)
    srels_default = f"{s_dir}/_rels/{s_base}.rels"
    srels_key = ci.get(srels_default.lower(), srels_default)

    d_idx = next(i for i in range(1, 99) if f"xl/drawings/drawing{i}.xml" not in ci)
    c_idx = next(i for i in range(1, 99) if f"xl/charts/chart{i}.xml" not in ci)
    d_path, c_path = f"xl/drawings/drawing{d_idx}.xml", f"xl/charts/chart{c_idx}.xml"
    d_rels_path = f"xl/drawings/_rels/drawing{d_idx}.xml.rels"

    srels = (
        ET.fromstring(orig[srels_key])
        if srels_key in orig
        else ET.Element(f"{{{NS_REL}}}Relationships", nsmap={None: NS_REL})
    )
    used_ids = {el.get("Id") for el in srels}
    rel_id = next(f"rId{i}" for i in range(1, 99) if f"rId{i}" not in used_ids)
    ET.SubElement(
        srels,
        f"{{{NS_REL}}}Relationship",
        Id=rel_id,
        Type=f"{NS_R}/drawing",
        Target=f"../drawings/drawing{d_idx}.xml",
    )

    sh_root = ET.fromstring(orig[sh_path])
    dr_el = ET.Element(f"{{{NS_SS}}}drawing", {f"{{{NS_R}}}id": rel_id})
    ins_at = next(
        (
            i
            for i, ch_el in enumerate(sh_root)
            if ET.QName(ch_el).localname in AFTER_DRAWING
        ),
        len(sh_root),
    )
    sh_root.insert(ins_at, dr_el)

    ct_key = ci["[content_types].xml"]
    ct_root = ET.fromstring(orig[ct_key])
    ET.SubElement(
        ct_root,
        f"{{{NS_CT}}}Override",
        PartName=f"/{d_path}",
        ContentType="application/vnd.openxmlformats-officedocument.drawing+xml",
    )
    ET.SubElement(
        ct_root,
        f"{{{NS_CT}}}Override",
        PartName=f"/{c_path}",
        ContentType="application/vnd.openxmlformats-officedocument.drawingml.chart+xml",
    )

    drels = ET.Element(f"{{{NS_REL}}}Relationships", nsmap={None: NS_REL})
    ET.SubElement(
        drels,
        f"{{{NS_REL}}}Relationship",
        Id="rId1",
        Type=f"{NS_R}/chart",
        Target=f"../charts/chart{c_idx}.xml",
    )

    updates = {
        ct_key: xml_bytes(ct_root),
        sh_path: xml_bytes(sh_root),
        srels_key: xml_bytes(srels),
        d_path: build_drawing_xml(),
        d_rels_path: xml_bytes(drels),
        c_path: build_chart_xml(sheet_prefix, end_row, dims, xs, ys, ref_x, ref_y),
    }
    with zipfile.ZipFile(out_path, "w", zipfile.ZIP_DEFLATED) as zout:
        for name, data in orig.items():
            if name not in updates:
                zout.writestr(name, data)
        for name, data in updates.items():
            zout.writestr(name, data)


if __name__ == "__main__":
    main()
