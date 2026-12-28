"""Add a native five-slice doughnut chart beside the first survey question."""

import os
import posixpath
import sys
import zipfile
from xml.sax.saxutils import escape

import openpyxl
from lxml import etree
from openpyxl.utils import get_column_letter

NS_MAIN = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
NS_XDR = "http://schemas.openxmlformats.org/drawingml/2006/spreadsheetDrawing"
NS_R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
NS_PR = "http://schemas.openxmlformats.org/package/2006/relationships"
NS_CT = "http://schemas.openxmlformats.org/package/2006/content-types"
REL_DRAW = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/drawing"
REL_CHART = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/chart"
CT_DRAW = "application/vnd.openxmlformats-officedocument.drawing+xml"
CT_CHART = "application/vnd.openxmlformats-officedocument.drawingml.chart+xml"

PALETTE = ["4874CB", "EE822F", "D99B00", "5FB336", "2EA9A0"]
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


def _sheet_part(entries, sheet_name):
    wb_xml = etree.fromstring(entries["xl/workbook.xml"])
    rels = {
        r.get("Id"): r.get("Target", "")
        for r in etree.fromstring(entries["xl/_rels/workbook.xml.rels"])
    }
    sheets = wb_xml.findall(f".//{{{NS_MAIN}}}sheet")
    chosen = next((s for s in sheets if s.get("name") == sheet_name), sheets[0])
    target = rels[chosen.get(f"{{{NS_R}}}id")]
    return (
        target.lstrip("/")
        if target.startswith("/")
        else posixpath.normpath(posixpath.join("xl", target))
    )


def _span_end(ws, from_col, from_row, width_emu, height_emu):
    c, rem_w = from_col, width_emu
    while True:
        dim = ws.column_dimensions.get(get_column_letter(c + 1))
        w = (
            (dim.width if dim and dim.width else None)
            or ws.sheet_format.defaultColWidth
            or 8.43
        )
        step = round((round(float(w) * 7) + 5) * 9525)
        if rem_w < step:
            break
        rem_w -= step
        c += 1
    r, rem_h = from_row, height_emu
    while True:
        dim = ws.row_dimensions.get(r + 1)
        h = (
            (dim.height if dim and dim.height else None)
            or ws.sheet_format.defaultRowHeight
            or 13.5
        )
        step = round(float(h) * 12700)
        if rem_h < step:
            break
        rem_h -= step
        r += 1
    return c, rem_w, r, rem_h


def _build_chart_xml(sheet_title, q_text, cats, vals):
    s_ref = (
        sheet_title
        if sheet_title.isascii() and sheet_title.isalnum()
        else "'" + sheet_title.replace("'", "''") + "'"
    )
    mid = (len(q_text) + 1) // 2
    q_lines = [q_text[:mid], q_text[mid:]] if len(q_text) > 8 else [q_text]
    title_ps = "".join(
        f'<a:p><a:pPr algn="ctr"><a:defRPr sz="1000" b="1"><a:solidFill><a:srgbClr val="174A55"/></a:solidFill>'
        f'<a:latin typeface="宋体"/><a:ea typeface="宋体"/></a:defRPr></a:pPr>'
        f'<a:r><a:rPr lang="zh-CN" sz="1000" b="1"><a:solidFill><a:srgbClr val="174A55"/></a:solidFill>'
        f'<a:latin typeface="宋体"/><a:ea typeface="宋体"/></a:rPr><a:t>{escape(line)}</a:t></a:r></a:p>'
        for line in q_lines
    )
    dpts = "".join(
        f'<c:dPt><c:idx val="{i}"/>'
        + ('<c:explosion val="28"/>' if i == 0 else "")
        + f'<c:spPr><a:pattFill prst="ltDnDiag"><a:fgClr><a:srgbClr val="{clr}"/></a:fgClr>'
        f'<a:bgClr><a:srgbClr val="FFFFFF"/></a:bgClr></a:pattFill>'
        f'<a:ln w="50800"><a:solidFill><a:srgbClr val="FFFFFF"/></a:solidFill></a:ln>'
        f'<a:effectLst><a:glow rad="101600"><a:srgbClr val="{clr}"><a:alpha val="40000"/></a:srgbClr>'
        f"</a:glow></a:effectLst></c:spPr></c:dPt>"
        for i, clr in enumerate(PALETTE)
    )
    total = sum(vals) or 1.0
    dlbls = "".join(
        f'<c:dLbl><c:idx val="{i}"/><c:tx><c:rich><a:bodyPr/><a:lstStyle/><a:p>'
        f'<a:pPr><a:defRPr sz="950" b="1"><a:solidFill><a:srgbClr val="{clr}"/></a:solidFill></a:defRPr></a:pPr>'
        f'<a:fld id="{{B5C8E1A0-4F2D-4E8B-9A1C-00000000000{i + 1}}}" type="PERCENTAGE">'
        f'<a:rPr lang="zh-CN" sz="950" b="1"><a:solidFill><a:srgbClr val="{clr}"/></a:solidFill>'
        f'<a:latin typeface="Times New Roman"/></a:rPr><a:t>{v / total:.2%}</a:t></a:fld></a:p></c:rich></c:tx>'
        f'<c:numFmt formatCode="0.00%" sourceLinked="0"/>'
        f'<c:spPr><a:solidFill><a:srgbClr val="FFFFFF"/></a:solidFill><a:ln><a:noFill/></a:ln></c:spPr>'
        f'<c:txPr><a:bodyPr/><a:lstStyle/><a:p><a:pPr><a:defRPr sz="950" b="1">'
        f'<a:solidFill><a:srgbClr val="{clr}"/></a:solidFill><a:latin typeface="Times New Roman"/></a:defRPr>'
        f'</a:pPr></a:p></c:txPr><c:showLegendKey val="0"/><c:showVal val="0"/><c:showCatName val="0"/>'
        f'<c:showSerName val="0"/><c:showPercent val="1"/><c:showBubbleSize val="0"/></c:dLbl>'
        for i, (v, clr) in enumerate(zip(vals, PALETTE))
    )
    cat_pts = "".join(
        f'<c:pt idx="{i}"><c:v>{escape(c)}</c:v></c:pt>' for i, c in enumerate(cats)
    )
    val_pts = "".join(
        f'<c:pt idx="{i}"><c:v>{repr(v)}</c:v></c:pt>' for i, v in enumerate(vals)
    )
    xml = (
        f'<c:chartSpace xmlns:c="http://schemas.openxmlformats.org/drawingml/2006/chart" '
        f'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" xmlns:r="{NS_R}">'
        f'<c:date1904 val="0"/><c:lang val="zh-CN"/><c:roundedCorners val="0"/><c:chart>'
        f'<c:title><c:tx><c:rich><a:bodyPr wrap="square" anchor="ctr"/><a:lstStyle/>{title_ps}</c:rich></c:tx>'
        f'<c:layout><c:manualLayout><c:xMode val="edge"/><c:yMode val="edge"/>'
        f'<c:x val="0.409"/><c:y val="0.380"/><c:w val="0.195"/><c:h val="0.15"/></c:manualLayout></c:layout>'
        f'<c:overlay val="1"/><c:spPr><a:noFill/><a:ln><a:noFill/></a:ln></c:spPr></c:title>'
        f'<c:autoTitleDeleted val="0"/><c:plotArea>'
        f'<c:layout><c:manualLayout><c:layoutTarget val="inner"/><c:xMode val="edge"/><c:yMode val="edge"/>'
        f'<c:x val="0.10"/><c:y val="0.04"/><c:w val="0.80"/><c:h val="0.80"/></c:manualLayout></c:layout>'
        f'<c:doughnutChart><c:varyColors val="1"/><c:ser><c:idx val="0"/><c:order val="0"/>'
        f'<c:tx><c:strRef><c:f>{escape(s_ref)}!$A$3</c:f><c:strCache><c:ptCount val="1"/>'
        f'<c:pt idx="0"><c:v>{escape(q_text)}</c:v></c:pt></c:strCache></c:strRef></c:tx>{dpts}'
        f'<c:dLbls>{dlbls}<c:numFmt formatCode="0.00%" sourceLinked="0"/>'
        f'<c:spPr><a:solidFill><a:srgbClr val="FFFFFF"/></a:solidFill><a:ln><a:noFill/></a:ln></c:spPr>'
        f'<c:txPr><a:bodyPr/><a:lstStyle/><a:p><a:pPr><a:defRPr sz="950" b="1">'
        f'<a:solidFill><a:srgbClr val="4874CB"/></a:solidFill><a:latin typeface="Times New Roman"/></a:defRPr>'
        f'</a:pPr></a:p></c:txPr><c:showLegendKey val="0"/><c:showVal val="0"/><c:showCatName val="0"/>'
        f'<c:showSerName val="0"/><c:showPercent val="1"/><c:showBubbleSize val="0"/><c:showLeaderLines val="0"/>'
        f'</c:dLbls><c:cat><c:strRef><c:f>{escape(s_ref)}!$B$3:$B$7</c:f><c:strCache><c:ptCount val="5"/>'
        f"{cat_pts}</c:strCache></c:strRef></c:cat><c:val><c:numRef><c:f>{escape(s_ref)}!$D$3:$D$7</c:f>"
        f'<c:numCache><c:formatCode>0.00%</c:formatCode><c:ptCount val="5"/>{val_pts}</c:numCache>'
        f'</c:numRef></c:val></c:ser><c:firstSliceAng val="0"/><c:holeSize val="68"/></c:doughnutChart>'
        f"<c:spPr><a:noFill/><a:ln><a:noFill/></a:ln></c:spPr></c:plotArea>"
        f'<c:legend><c:legendPos val="b"/><c:overlay val="0"/><c:txPr><a:bodyPr/><a:lstStyle/><a:p><a:pPr>'
        f'<a:defRPr sz="900"><a:solidFill><a:srgbClr val="333333"/></a:solidFill>'
        f'<a:latin typeface="宋体"/><a:ea typeface="宋体"/></a:defRPr></a:pPr></a:p></c:txPr></c:legend>'
        f'<c:plotVisOnly val="1"/><c:dispBlanksAs val="gap"/></c:chart>'
        f'<c:spPr><a:solidFill><a:srgbClr val="FFFFFF"/></a:solidFill><a:ln><a:noFill/></a:ln></c:spPr></c:chartSpace>'
    )
    return etree.tostring(
        etree.fromstring(xml), xml_declaration=True, encoding="UTF-8", standalone=True
    )


def _anchor_node(fc, fco, fr, fro, tc, tco, tr, tro, rid):
    return etree.fromstring(
        f'<xdr:twoCellAnchor xmlns:xdr="{NS_XDR}" xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
        f'xmlns:r="{NS_R}"><xdr:from><xdr:col>{fc}</xdr:col><xdr:colOff>{fco}</xdr:colOff>'
        f"<xdr:row>{fr}</xdr:row><xdr:rowOff>{fro}</xdr:rowOff></xdr:from>"
        f"<xdr:to><xdr:col>{tc}</xdr:col><xdr:colOff>{tco}</xdr:colOff>"
        f"<xdr:row>{tr}</xdr:row><xdr:rowOff>{tro}</xdr:rowOff></xdr:to>"
        f'<xdr:graphicFrame macro=""><xdr:nvGraphicFramePr><xdr:cNvPr id="2" name="Chart 1"/>'
        f'<xdr:cNvGraphicFramePr/></xdr:nvGraphicFramePr><xdr:xfrm><a:off x="0" y="0"/><a:ext cx="0" cy="0"/></xdr:xfrm>'
        f'<a:graphic><a:graphicData uri="http://schemas.openxmlformats.org/drawingml/2006/chart">'
        f'<c:chart xmlns:c="http://schemas.openxmlformats.org/drawingml/2006/chart" r:id="{rid}"/>'
        f"</a:graphicData></a:graphic></xdr:graphicFrame><xdr:clientData/></xdr:twoCellAnchor>"
    )


def _add_rel(entries, part_name, rel_type, target):
    rels_path = posixpath.join(
        posixpath.dirname(part_name), "_rels", posixpath.basename(part_name) + ".rels"
    )
    root = (
        etree.fromstring(entries[rels_path])
        if rels_path in entries
        else etree.Element(f"{{{NS_PR}}}Relationships", nsmap={None: NS_PR})
    )
    used = {r.get("Id") for r in root}
    idx = 1
    while f"rId{idx}" in used:
        idx += 1
    rid = f"rId{idx}"
    etree.SubElement(
        root, f"{{{NS_PR}}}Relationship", Id=rid, Type=rel_type, Target=target
    )
    entries[rels_path] = etree.tostring(
        root, xml_declaration=True, encoding="UTF-8", standalone=True
    )
    return rid


def main():
    in_dir = sys.argv[1] if len(sys.argv) > 1 else "/workspace/input"
    out_dir = sys.argv[2] if len(sys.argv) > 2 else "/workspace/output"
    os.makedirs(out_dir, exist_ok=True)
    pref = "乡村公共服务调查汇总.xlsx"
    xlsx_files = [
        f
        for f in sorted(os.listdir(in_dir))
        if f.lower().endswith(".xlsx") and not f.startswith(("~$", "."))
    ]
    fname = pref if pref in xlsx_files else xlsx_files[0]
    in_xlsx, out_xlsx = os.path.join(in_dir, fname), os.path.join(out_dir, fname)

    wb = openpyxl.load_workbook(in_xlsx, data_only=True)
    ws = wb["Sheet1"] if "Sheet1" in wb.sheetnames else wb[wb.sheetnames[0]]
    q_text = str(ws["A3"].value).strip()
    cats = [str(ws.cell(r, 2).value).strip() for r in range(3, 8)]
    vals = [float(ws.cell(r, 4).value) for r in range(3, 8)]
    tc, tco, tr, tro = _span_end(ws, 5, 2, round(15.0 * 360000), round(11.5 * 360000))
    sheet_title = ws.title
    wb.close()

    with zipfile.ZipFile(in_xlsx, "r") as zf:
        entries = {n: zf.read(n) for n in zf.namelist()}

    sheet_part = _sheet_part(entries, sheet_title)
    sheet_root = etree.fromstring(entries[sheet_part])
    c_idx = next(i for i in range(1, 99) if f"xl/charts/chart{i}.xml" not in entries)
    chart_part = f"xl/charts/chart{c_idx}.xml"
    entries[chart_part] = _build_chart_xml(sheet_title, q_text, cats, vals)

    draw_el = sheet_root.find(f"{{{NS_MAIN}}}drawing")
    if draw_el is None:
        d_idx = next(
            i for i in range(1, 99) if f"xl/drawings/drawing{i}.xml" not in entries
        )
        draw_part = f"xl/drawings/drawing{d_idx}.xml"
        d_rid = _add_rel(
            entries,
            sheet_part,
            REL_DRAW,
            posixpath.relpath(draw_part, posixpath.dirname(sheet_part)),
        )
        new_draw = etree.Element(f"{{{NS_MAIN}}}drawing", nsmap={"r": NS_R})
        new_draw.set(f"{{{NS_R}}}id", d_rid)
        pos = next(
            (
                i
                for i, ch in enumerate(sheet_root)
                if ch.tag.split("}")[-1] in AFTER_DRAWING
            ),
            len(sheet_root),
        )
        sheet_root.insert(pos, new_draw)
        entries[sheet_part] = etree.tostring(
            sheet_root, xml_declaration=True, encoding="UTF-8", standalone=True
        )
        ws_dr = etree.Element(
            f"{{{NS_XDR}}}wsDr",
            nsmap={
                "xdr": NS_XDR,
                "a": "http://schemas.openxmlformats.org/drawingml/2006/main",
                "r": NS_R,
            },
        )
    else:
        s_rels = posixpath.join(
            posixpath.dirname(sheet_part),
            "_rels",
            posixpath.basename(sheet_part) + ".rels",
        )
        t_map = {
            r.get("Id"): r.get("Target", "") for r in etree.fromstring(entries[s_rels])
        }
        tgt = t_map[draw_el.get(f"{{{NS_R}}}id")]
        draw_part = (
            tgt.lstrip("/")
            if tgt.startswith("/")
            else posixpath.normpath(posixpath.join(posixpath.dirname(sheet_part), tgt))
        )
        ws_dr = etree.fromstring(entries[draw_part])

    c_rid = _add_rel(
        entries,
        draw_part,
        REL_CHART,
        posixpath.relpath(chart_part, posixpath.dirname(draw_part)),
    )
    ws_dr.append(_anchor_node(5, 0, 2, 0, tc, tco, tr, tro, c_rid))
    entries[draw_part] = etree.tostring(
        ws_dr, xml_declaration=True, encoding="UTF-8", standalone=True
    )

    ct_root = etree.fromstring(entries["[Content_Types].xml"])
    known = {el.get("PartName") for el in ct_root.findall(f"{{{NS_CT}}}Override")}
    for part, ctype in ((f"/{draw_part}", CT_DRAW), (f"/{chart_part}", CT_CHART)):
        if part not in known:
            etree.SubElement(
                ct_root, f"{{{NS_CT}}}Override", PartName=part, ContentType=ctype
            )
    entries["[Content_Types].xml"] = etree.tostring(
        ct_root, xml_declaration=True, encoding="UTF-8", standalone=True
    )

    with zipfile.ZipFile(out_xlsx, "w", zipfile.ZIP_DEFLATED) as zf:
        for name, data in entries.items():
            zf.writestr(name, data)

    openpyxl.load_workbook(out_xlsx).close()


if __name__ == "__main__":
    main()
