"""Add an editable 3-D clustered column chart to the existing shipment dashboard."""

import html
import math
import re
import sys
from pathlib import Path
from zipfile import ZipFile

from lxml import etree
from openpyxl import load_workbook

SERIES_COLORS = ("3B82F6", "F97316", "10B981")
REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
PKG = "http://schemas.openxmlformats.org/package/2006/relationships"
XDR = "http://schemas.openxmlformats.org/drawingml/2006/spreadsheetDrawing"


def build_anchor(chart_rid, cnv_id):
    xml = (
        '<xdr:twoCellAnchor xmlns:xdr="http://schemas.openxmlformats.org/drawingml/2006/spreadsheetDrawing" '
        'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
        'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
        "<xdr:from><xdr:col>0</xdr:col><xdr:colOff>0</xdr:colOff><xdr:row>6</xdr:row><xdr:rowOff>0</xdr:rowOff></xdr:from>"
        "<xdr:to><xdr:col>11</xdr:col><xdr:colOff>0</xdr:colOff><xdr:row>32</xdr:row><xdr:rowOff>0</xdr:rowOff></xdr:to>"
        '<xdr:graphicFrame macro="">'
        f'<xdr:nvGraphicFramePr><xdr:cNvPr id="{cnv_id}" name="Chart 1"/><xdr:cNvGraphicFramePr/></xdr:nvGraphicFramePr>'
        '<xdr:xfrm><a:off x="0" y="0"/><a:ext cx="6480000" cy="3960000"/></xdr:xfrm>'
        '<a:graphic><a:graphicData uri="http://schemas.openxmlformats.org/drawingml/2006/chart">'
        f'<c:chart xmlns:c="http://schemas.openxmlformats.org/drawingml/2006/chart" r:id="{chart_rid}"/>'
        "</a:graphicData></a:graphic></xdr:graphicFrame><xdr:clientData/></xdr:twoCellAnchor>"
    )
    return etree.fromstring(xml.encode("utf-8"))


def build_chart_xml(sheet_name, cats, years, data_rows):
    sh_ref = (
        sheet_name
        if re.match(r"^[A-Za-z0-9_]+$", sheet_name)
        else "'" + sheet_name.replace("'", "''") + "'"
    )
    sh_esc = html.escape(sh_ref)
    max_val = max(float(v) for row in data_rows for v in row)
    axis_max = min(20000, max(10000, int(math.ceil(max_val / 2000.0) * 2000)))
    font_tags = (
        '<a:latin typeface="Microsoft YaHei"/><a:ea typeface="Microsoft YaHei"/>'
    )
    txpr = lambda sz: (
        f'<c:txPr><a:bodyPr/><a:lstStyle/><a:p><a:pPr><a:defRPr sz="{sz}">{font_tags}</a:defRPr></a:pPr><a:endParaRPr lang="zh-CN"/></a:p></c:txPr>'
    )
    ttl = lambda text, sz: (
        f'<c:title><c:tx><c:rich><a:bodyPr/><a:lstStyle/><a:p><a:pPr><a:defRPr sz="{sz}" b="1">{font_tags}</a:defRPr></a:pPr>'
        f'<a:r><a:rPr lang="zh-CN" sz="{sz}" b="1">{font_tags}</a:rPr><a:t>{html.escape(text)}</a:t></a:r></a:p></c:rich></c:tx><c:overlay val="0"/></c:title>'
    )
    cat_pts = "".join(
        f'<c:pt idx="{j}"><c:v>{html.escape(str(c))}</c:v></c:pt>'
        for j, c in enumerate(cats)
    )
    sers = []
    for i in range(3):
        r = 3 + i
        v_pts = "".join(
            f'<c:pt idx="{j}"><c:v>{data_rows[i][j]}</c:v></c:pt>'
            for j in range(len(cats))
        )
        sers.append(
            f'<c:ser><c:idx val="{i}"/><c:order val="{i}"/>'
            f'<c:tx><c:strRef><c:f>{sh_esc}!$A${r}</c:f><c:strCache><c:ptCount val="1"/><c:pt idx="0"><c:v>{html.escape(str(years[i]))}</c:v></c:pt></c:strCache></c:strRef></c:tx>'
            f'<c:spPr><a:solidFill><a:srgbClr val="{SERIES_COLORS[i]}"/></a:solidFill></c:spPr><c:invertIfNegative val="0"/>'
            f'<c:cat><c:strRef><c:f>{sh_esc}!$B$2:$E$2</c:f><c:strCache><c:ptCount val="{len(cats)}"/>{cat_pts}</c:strCache></c:strRef></c:cat>'
            f'<c:val><c:numRef><c:f>{sh_esc}!$B${r}:$E${r}</c:f><c:numCache><c:formatCode>#,##0</c:formatCode><c:ptCount val="{len(cats)}"/>{v_pts}</c:numCache></c:numRef></c:val></c:ser>'
        )
    xml = (
        '<c:chartSpace xmlns:c="http://schemas.openxmlformats.org/drawingml/2006/chart" '
        'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
        'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
        '<c:date1904 val="0"/><c:lang val="zh-CN"/><c:roundedCorners val="0"/><c:chart>'
        f'{ttl("区域出货量变化趋势图", 1200)}<c:autoTitleDeleted val="0"/>'
        '<c:view3D><c:rotX val="15"/><c:rotY val="20"/><c:depthPercent val="100"/><c:rAngAx val="1"/></c:view3D>'
        '<c:floor><c:thickness val="0"/></c:floor><c:sideWall><c:thickness val="0"/></c:sideWall><c:backWall><c:thickness val="0"/></c:backWall>'
        '<c:plotArea><c:layout/><c:bar3DChart><c:barDir val="col"/><c:grouping val="clustered"/><c:varyColors val="0"/>'
        f'{"".join(sers)}<c:dLbls><c:numFmt formatCode="#,##0" sourceLinked="0"/>{txpr(900)}'
        '<c:showLegendKey val="0"/><c:showVal val="1"/><c:showCatName val="0"/><c:showSerName val="0"/><c:showPercent val="0"/><c:showBubbleSize val="0"/></c:dLbls>'
        '<c:gapWidth val="150"/><c:gapDepth val="150"/><c:shape val="box"/><c:axId val="100"/><c:axId val="200"/><c:axId val="300"/></c:bar3DChart>'
        f'<c:catAx><c:axId val="100"/><c:scaling><c:orientation val="minMax"/></c:scaling><c:delete val="0"/><c:axPos val="b"/>{ttl("销售区域", 1000)}'
        '<c:numFmt formatCode="General" sourceLinked="1"/><c:majorTickMark val="out"/><c:minorTickMark val="none"/><c:tickLblPos val="nextTo"/>'
        '<c:crossAx val="200"/><c:crosses val="autoZero"/><c:auto val="1"/><c:lblAlgn val="ctr"/><c:lblOffset val="100"/></c:catAx>'
        f'<c:valAx><c:axId val="200"/><c:scaling><c:orientation val="minMax"/><c:max val="{axis_max}"/><c:min val="0"/></c:scaling><c:delete val="0"/><c:axPos val="l"/>'
        '<c:majorGridlines><c:spPr><a:ln w="9525"><a:solidFill><a:srgbClr val="E2E8F0"/></a:solidFill></a:ln></c:spPr></c:majorGridlines>'
        f'{ttl("出货量", 1000)}<c:numFmt formatCode="#,##0" sourceLinked="0"/><c:majorTickMark val="out"/><c:minorTickMark val="none"/><c:tickLblPos val="nextTo"/>'
        '<c:crossAx val="100"/><c:crosses val="autoZero"/><c:crossBetween val="between"/><c:majorUnit val="2000"/></c:valAx>'
        f'<c:serAx><c:axId val="300"/><c:scaling><c:orientation val="minMax"/></c:scaling><c:delete val="0"/><c:axPos val="b"/>{ttl("年份", 1000)}'
        '<c:majorTickMark val="out"/><c:minorTickMark val="none"/><c:tickLblPos val="nextTo"/><c:crossAx val="200"/><c:crosses val="autoZero"/>'
        '<c:tickLblSkip val="1"/><c:tickMarkSkip val="1"/></c:serAx></c:plotArea>'
        f'<c:legend><c:legendPos val="b"/><c:overlay val="0"/>{txpr(900)}</c:legend>'
        '<c:plotVisOnly val="1"/><c:dispBlanksAs val="gap"/><c:showDLblsOverMax val="0"/></c:chart>'
        '<c:spPr><a:solidFill><a:srgbClr val="FFFFFF"/></a:solidFill><a:ln w="9525"><a:solidFill><a:srgbClr val="D9D9D9"/></a:solidFill></a:ln></c:spPr>'
        f"{txpr(900)}</c:chartSpace>"
    )
    return xml.encode("utf-8")


def solve(inputs: Path, output: Path):
    (source,) = inputs.glob("*.xlsx")
    book = load_workbook(source, read_only=True, data_only=True)
    try:
        sheet = book.worksheets[0]
        name = sheet.title
        rows = list(sheet.iter_rows(min_row=2, max_row=5, max_col=5, values_only=True))
    finally:
        book.close()
    categories = rows[0][1:]
    years = [str(row[0]) for row in rows[1:]]
    values = [row[1:] for row in rows[1:]]
    chart = build_chart_xml(name, categories, years, values)
    output.mkdir(parents=True, exist_ok=True)
    sheet_part = "xl/worksheets/sheet1.xml"
    sheet_rels = "xl/worksheets/_rels/sheet1.xml.rels"
    drawing_part = "xl/drawings/drawing1.xml"
    drawing_rels = "xl/drawings/_rels/drawing1.xml.rels"
    chart_part = "xl/charts/chart1.xml"
    with ZipFile(source) as original, ZipFile(output / source.name, "w") as final:
        types = etree.fromstring(original.read("[Content_Types].xml"))
        worksheet = etree.fromstring(original.read(sheet_part))
        assert worksheet.find("{*}drawing") is None
        rels = (
            etree.fromstring(original.read(sheet_rels))
            if sheet_rels in original.namelist()
            else etree.Element(f"{{{PKG}}}Relationships", nsmap={None: PKG})
        )
        used = {r.get("Id") for r in rels}
        rid = next(f"rId{i}" for i in range(1, len(used) + 2) if f"rId{i}" not in used)
        etree.SubElement(
            rels,
            f"{{{PKG}}}Relationship",
            Id=rid,
            Type=REL + "/drawing",
            Target="../drawings/drawing1.xml",
        )
        marker = etree.Element(f"{{{etree.QName(worksheet).namespace}}}drawing")
        marker.set(f"{{{REL}}}id", rid)
        tail = worksheet.find("{*}extLst")
        worksheet.insert(
            worksheet.index(tail) if tail is not None else len(worksheet), marker
        )
        for part, kind in ((drawing_part, "drawing"), (chart_part, "drawingml.chart")):
            ct = "application/vnd.openxmlformats-officedocument." + kind + "+xml"
            etree.SubElement(
                types,
                f"{{{etree.QName(types).namespace}}}Override",
                PartName="/" + part,
                ContentType=ct,
            )
        drawing = etree.Element(f"{{{XDR}}}wsDr", nsmap={"xdr": XDR})
        drawing.append(build_anchor("rId1", 1))
        chart_refs = etree.Element(f"{{{PKG}}}Relationships", nsmap={None: PKG})
        etree.SubElement(
            chart_refs,
            f"{{{PKG}}}Relationship",
            Id="rId1",
            Type=REL + "/chart",
            Target="../charts/chart1.xml",
        )
        changed = {
            sheet_part: worksheet,
            sheet_rels: rels,
            "[Content_Types].xml": types,
            drawing_part: drawing,
            drawing_rels: chart_refs,
        }
        for member in original.infolist():
            if member.filename not in changed:
                final.writestr(member, original.read(member))
        for path, node in changed.items():
            final.writestr(
                path,
                etree.tostring(
                    node, encoding="UTF-8", xml_declaration=True, standalone=True
                ),
            )
        final.writestr(chart_part, chart)


if __name__ == "__main__":
    solve(
        *(
            map(Path, sys.argv[1:])
            if len(sys.argv) > 1
            else (Path("/workspace/input"), Path("/workspace/output"))
        )
    )
