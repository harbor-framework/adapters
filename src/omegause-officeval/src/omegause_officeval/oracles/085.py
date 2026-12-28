"""Add editable S11 plots and the -10 dB reference shown in the supplied figure."""

import sys
from io import BytesIO
from pathlib import Path
from xml.etree import ElementTree as ET
from zipfile import ZIP_DEFLATED, ZipFile

from openpyxl import load_workbook
from openpyxl.chart import Reference, ScatterChart, Series
from openpyxl.chart.data_source import NumData, NumVal
from openpyxl.chart.layout import Layout, ManualLayout
from openpyxl.xml.constants import (
    CHART_NS,
    CHARTSHAPE_TYPE,
    DRAWING_NS,
    PKG_REL_NS,
    REL_NS,
)


def literal(values):
    return NumData(ptCount=len(values), pt=[NumVal(idx=i, v=v) for i, v in enumerate(values)])


def save_with_reference_line(book, path):
    """Anchor the threshold to the chart area, independently of the measured series."""
    stream = BytesIO()
    book.save(stream)
    part = "xl/drawings/s11-threshold.xml"
    cdr = "http://schemas.openxmlformats.org/drawingml/2006/chartDrawing"
    # The plot spans (0.13, 0.05) to (0.97, 0.84); -10 is 2/16 from the top.
    level = 0.05 + 0.79 * 2 / 16
    drawing = f"""<c:userShapes xmlns:c="{CHART_NS}" xmlns:cdr="{cdr}" xmlns:a="{DRAWING_NS}">
      <cdr:relSizeAnchor>
        <cdr:from><cdr:x>0.13</cdr:x><cdr:y>{level}</cdr:y></cdr:from>
        <cdr:to><cdr:x>0.97</cdr:x><cdr:y>{level}</cdr:y></cdr:to>
        <cdr:sp><cdr:nvSpPr><cdr:cNvPr id="1" name="-10 dB"/><cdr:cNvSpPr/></cdr:nvSpPr>
          <cdr:spPr><a:prstGeom prst="line"><a:avLst/></a:prstGeom>
            <a:ln w="12700"><a:solidFill><a:srgbClr val="888888"/></a:solidFill>
            <a:prstDash val="dash"/></a:ln></cdr:spPr>
        </cdr:sp>
      </cdr:relSizeAnchor></c:userShapes>"""
    relationships = ET.Element("Relationships", xmlns=PKG_REL_NS)
    ET.SubElement(
        relationships,
        "Relationship",
        Id="rIdThreshold",
        Type=REL_NS + "/chartUserShapes",
        Target="../drawings/s11-threshold.xml",
    )
    with ZipFile(stream) as src, ZipFile(path, "w", ZIP_DEFLATED) as out:
        for item in src.infolist():
            data = src.read(item)
            if item.filename == "xl/charts/chart1.xml":
                root = ET.fromstring(data)
                ET.SubElement(
                    root, f"{{{CHART_NS}}}userShapes", {f"{{{REL_NS}}}id": "rIdThreshold"}
                )
                data = ET.tostring(root, encoding="utf-8")
            elif item.filename == "[Content_Types].xml":
                root = ET.fromstring(data)
                ET.SubElement(
                    root,
                    root.tag.replace("Types", "Override"),
                    PartName="/" + part,
                    ContentType=CHARTSHAPE_TYPE,
                )
                data = ET.tostring(root, encoding="utf-8")
            out.writestr(item, data)
        out.writestr(part, drawing)
        out.writestr(
            "xl/charts/_rels/chart1.xml.rels", ET.tostring(relationships, encoding="utf-8")
        )


def solve(inputs, output):
    output.mkdir(parents=True, exist_ok=True)
    for file in sorted(inputs.glob("*.xlsx")):
        book = load_workbook(file)
        sheet = book.active
        chart = ScatterChart()
        chart.scatterStyle = "lineMarker"
        chart.width, chart.height = 18, 11
        chart.legend = None
        chart.layout = Layout(
            manualLayout=ManualLayout(
                layoutTarget="inner", xMode="edge", yMode="edge", x=0.13, y=0.05, w=0.84, h=0.79
            )
        )
        chart.x_axis.title, chart.y_axis.title = "频率（GHz）", "S11"
        for axis, low, high, position in [(chart.x_axis, 0, 24, "b"), (chart.y_axis, -24, -8, "l")]:
            axis.scaling.min, axis.scaling.max = low, high
            axis.axPos, axis.majorUnit = position, 4
            axis.majorGridlines = None
            axis.crosses = "min"
            axis.tickLblPos = "low"
        freq = Reference(sheet, min_col=1, min_row=2, max_row=sheet.max_row)
        values = Reference(sheet, min_col=2, min_row=2, max_row=sheet.max_row)
        curve = Series(values, freq)
        curve.xVal.numRef.numCache = literal([cell.value for cell in sheet["A"][1:]])
        curve.yVal.numRef.numCache = literal([cell.value for cell in sheet["B"][1:]])
        curve.smooth = False
        curve.marker.symbol, curve.marker.size = "circle", 5
        curve.marker.graphicalProperties.solidFill = "1014B6"
        curve.marker.graphicalProperties.line.solidFill = "1014B6"
        curve.graphicalProperties.line.solidFill = "1014B6"
        curve.graphicalProperties.line.width = 22225
        chart.series.append(curve)
        sheet.add_chart(chart, "D2")
        save_with_reference_line(book, output / file.name)


if __name__ == "__main__":
    solve(
        *(
            map(Path, sys.argv[1:])
            if len(sys.argv) > 1
            else (Path("/workspace/input"), Path("/workspace/output"))
        )
    )
