"""Attach editable DrawingML shapes to a generated workbook's single chart."""

from io import BytesIO
import xml.etree.ElementTree as ET
from zipfile import ZIP_DEFLATED, ZipFile


CHART = "http://schemas.openxmlformats.org/drawingml/2006/chart"
DRAWING = "http://schemas.openxmlformats.org/drawingml/2006/chartDrawing"
ART = "http://schemas.openxmlformats.org/drawingml/2006/main"
OFFICE_REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
PACKAGE_REL = "http://schemas.openxmlformats.org/package/2006/relationships"
TYPES = "http://schemas.openxmlformats.org/package/2006/content-types"
CHART_PART = "xl/charts/chart1.xml"
DRAWING_PART = "xl/drawings/chartDrawing1.xml"

for prefix, namespace in (("c", CHART), ("cdr", DRAWING), ("a", ART), ("r", OFFICE_REL)):
    ET.register_namespace(prefix, namespace)


def tag(namespace, name):
    return f"{{{namespace}}}{name}"


def write_chart_drawing(content, destination, drawing, prepare_chart=None):
    relationships = ET.Element(tag(PACKAGE_REL, "Relationships"))
    ET.SubElement(relationships, tag(PACKAGE_REL, "Relationship"), {
        "Id": "rId1", "Type": f"{OFFICE_REL}/chartUserShapes", "Target": "../drawings/chartDrawing1.xml",
    })
    with ZipFile(BytesIO(content)) as original, ZipFile(destination, "w", compression=ZIP_DEFLATED) as result:
        chart = ET.fromstring(original.read(CHART_PART))
        if prepare_chart is not None:
            prepare_chart(chart)
        ET.SubElement(chart, tag(CHART, "userShapes"), {tag(OFFICE_REL, "id"): "rId1"})

        types = ET.fromstring(original.read("[Content_Types].xml"))
        ET.SubElement(types, tag(TYPES, "Override"), {
            "PartName": f"/{DRAWING_PART}",
            "ContentType": "application/vnd.openxmlformats-officedocument.drawingml.chartshapes+xml",
        })
        replacements = {CHART_PART: ET.tostring(chart), "[Content_Types].xml": ET.tostring(types)}
        for name in original.namelist():
            result.writestr(name, replacements[name] if name in replacements else original.read(name))
        result.writestr(DRAWING_PART, ET.tostring(drawing))
        result.writestr("xl/charts/_rels/chart1.xml.rels", ET.tostring(relationships))
