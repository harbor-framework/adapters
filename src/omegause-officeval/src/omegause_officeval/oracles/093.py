"""Place two overlapping, editable pentagons beside the item number in C32."""

import sys
from pathlib import Path
from zipfile import ZipFile

from lxml import etree

XDR = "http://schemas.openxmlformats.org/drawingml/2006/spreadsheetDrawing"
ART = "http://schemas.openxmlformats.org/drawingml/2006/main"
REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"


def draw_pentagon(drawing, index, left, angle):
    size = 365760
    top = 83820
    anchor = etree.SubElement(drawing, f"{{{XDR}}}twoCellAnchor", editAs="twoCell")
    for tag, x, y in (("from", left, top), ("to", left + size, top + size)):
        loc = etree.SubElement(anchor, f"{{{XDR}}}{tag}")
        for name, value in (("col", 2), ("colOff", x), ("row", 31), ("rowOff", y)):
            etree.SubElement(loc, f"{{{XDR}}}{name}").text = str(value)
    shape = etree.SubElement(anchor, f"{{{XDR}}}sp")
    nv = etree.SubElement(shape, f"{{{XDR}}}nvSpPr")
    etree.SubElement(nv, f"{{{XDR}}}cNvPr", id=str(index), name=f"Pentagon {index}")
    etree.SubElement(nv, f"{{{XDR}}}cNvSpPr")
    props = etree.SubElement(shape, f"{{{XDR}}}spPr")
    transform = etree.SubElement(props, f"{{{ART}}}xfrm", rot=str(angle * 60000))
    etree.SubElement(transform, f"{{{ART}}}off", x="0", y="0")
    etree.SubElement(transform, f"{{{ART}}}ext", cx=str(size), cy=str(size))
    geom = etree.SubElement(props, f"{{{ART}}}prstGeom", prst="pentagon")
    etree.SubElement(geom, f"{{{ART}}}avLst")
    etree.SubElement(props, f"{{{ART}}}noFill")
    line = etree.SubElement(props, f"{{{ART}}}ln", w="19050")
    fill = etree.SubElement(line, f"{{{ART}}}solidFill")
    etree.SubElement(fill, f"{{{ART}}}srgbClr", val="000000")
    etree.SubElement(anchor, f"{{{XDR}}}clientData")


def solve(inputs: Path, output: Path):
    (source,) = inputs.glob("*.xlsx")
    output.mkdir(parents=True, exist_ok=True)
    drawing = etree.Element(f"{{{XDR}}}wsDr", nsmap={"xdr": XDR, "a": ART})
    draw_pentagon(drawing, 1, 360000, 20)
    draw_pentagon(drawing, 2, 570000, 350)
    sheet_part = "xl/worksheets/sheet1.xml"
    rels_part = "xl/worksheets/_rels/sheet1.xml.rels"
    drawing_part = "xl/drawings/drawing1.xml"
    with ZipFile(source) as original, ZipFile(output / source.name, "w") as result:
        types = etree.fromstring(original.read("[Content_Types].xml"))
        sheet = etree.fromstring(original.read(sheet_part))
        rels = etree.fromstring(original.read(rels_part))
        assert (
            drawing_part not in original.namelist() and sheet.find("{*}drawing") is None
        )
        rel_id = f"rId{max(int(r.get('Id')[3:]) for r in rels) + 1}"
        etree.SubElement(
            types,
            f"{{{etree.QName(types).namespace}}}Override",
            PartName="/" + drawing_part,
            ContentType="application/vnd.openxmlformats-officedocument.drawing+xml",
        )
        etree.SubElement(
            rels,
            f"{{{etree.QName(rels).namespace}}}Relationship",
            Id=rel_id,
            Type=REL + "/drawing",
            Target="../drawings/drawing1.xml",
        )
        marker = etree.SubElement(sheet, f"{{{etree.QName(sheet).namespace}}}drawing")
        marker.set(f"{{{REL}}}id", rel_id)
        changed = {sheet_part: sheet, rels_part: rels, "[Content_Types].xml": types}
        for member in original.infolist():
            if member.filename in changed:
                data = etree.tostring(
                    changed[member.filename], encoding="UTF-8", xml_declaration=True
                )
            else:
                data = original.read(member)
            result.writestr(member, data)
        result.writestr(
            drawing_part,
            etree.tostring(drawing, encoding="UTF-8", xml_declaration=True),
        )


if __name__ == "__main__":
    solve(
        *(
            map(Path, sys.argv[1:])
            if len(sys.argv) > 1
            else (Path("/workspace/input"), Path("/workspace/output"))
        )
    )
