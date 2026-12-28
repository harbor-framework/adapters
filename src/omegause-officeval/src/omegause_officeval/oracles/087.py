"""Fill the school template with the student exercises and illustrations from the source."""

from copy import deepcopy
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

from lxml import etree as ET
from openpyxl import load_workbook

INPUT = Path("/workspace/input")
OUTPUT = Path("/workspace/output/分层作业设计.xlsx")
S = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
X = "{http://schemas.openxmlformats.org/drawingml/2006/spreadsheetDrawing}"
A = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
R = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
REL = "{http://schemas.openxmlformats.org/package/2006/relationships}"
CT = "{http://schemas.openxmlformats.org/package/2006/content-types}"
SHEET = "xl/worksheets/sheet1.xml"
DRAWING = "xl/drawings/drawing1.xml"
RELS = "xl/drawings/_rels/drawing1.xml.rels"
EMU = 12700


def xml(element):
    return ET.tostring(element, encoding="UTF-8", xml_declaration=True, standalone=True)


def exercise_text(source):
    pad = "　" * 13
    return {
        "B3": f"{source['A1'].value}\n分层要求：基础层（基础类）为必做题，提高层（提升类）为必做题，拓展层（拓展类）为选做题。",
        "C4": "\n".join(
            [
                "1.给词语选择正确的读音画“√”。",
                "  晨露              清风                  细雨              晚霞              游",
                "chén lù（  ）  qīng fēng（  ）  xì yǔ（  ）  wǎn xiá（  ）  yóu（  ）",
                "chēn lù（  ）  qīn fēng  （  ）  xī yǔ（  ）  xiá wǎn（  ）  yǒu（  ）",
                "2.看拼音，写词语。",
                "    qīng chén             xiǎo yǔ             hé fēng",
                "",
                "",
                "        太阳从山后慢慢升起，        轻轻落在窗前，        送来阵阵清香。",
                "    huā duǒ               niǎo ér             fēi",
                "",
                "",
                "花园里的        开得正好，        从树梢掠过，        进了安静的小院。",
                "3.你能圈出这几个词中表示自然景物的字吗？",
                "    晨露          细雨          晚霞",
                "4.连一连。",
                "    晨露        午阳        晚霞        夜风",
                "",
                "     亮          暖          红          轻",
            ]
        ),
        "C5": "\n".join(
            [
                "1.词语接龙。",
                "清晨  →  (        )  →  (        )  →  (        )",
                "2.照样子，看图说一说。",
                pad + "例：微风轻",
                pad + "小鸟 (      )    纸鸢 (      )",
                pad + "柳叶 (      )    云朵 (      )",
                pad + "溪水 (      )",
                "",
                "3.仔细观察图片，填一填。",
                "",
                "",
                "",
                "",
                "",
                "清风吹过，河岸边铺满了嫩嫩的　　　　，草地上点缀着",
                "",
                "五颜六色的　　　　，清亮的　　　　中，　　　　慢慢游来游去，还",
                "",
                "轻轻划出了　　纹。远处的　　　　上开着浅浅的　　　　。",
                "",
                "一群小鸟正快活地　　　　林间。",
            ]
        ),
        "C6": source["B13"].value,
        "B7": f"自我评价：{source['B14'].value}\n\n教师评价：\n\n",
    }


def fill_template(sheet, styles, source):
    formats = styles.find(S + "cellXfs")
    for address, value in exercise_text(source).items():
        cell = sheet.find(f".//{S}c[@r='{address}']")
        fmt = deepcopy(formats[int(cell.get("s"))])
        align = fmt.find(S + "alignment")
        if align is None:
            align = ET.SubElement(fmt, S + "alignment")
        align.set("horizontal", "left")
        align.set("vertical", "center" if address in ("B3", "C6") else "top")
        align.set("wrapText", "1")
        fmt.set("applyAlignment", "1")
        cell.set("s", str(len(formats)))
        formats.append(fmt)
        cell.set("t", "inlineStr")
        ET.SubElement(ET.SubElement(cell, S + "is"), S + "t").text = value
    formats.set("count", str(len(formats)))
    properties = sheet.find(S + "sheetPr")
    ET.SubElement(properties, S + "pageSetUpPr", fitToPage="1")
    page_setup = sheet.find(S + "pageSetup")
    page_setup.set("fitToWidth", "1")
    page_setup.set("fitToHeight", "0")
    for row, height in ((4, 335), (5, 365)):
        sheet.find(f".//{S}row[@r='{row}']").set("ht", str(height))


def place_illustrations(parts, source, sheet):
    original = ET.fromstring(source.read(DRAWING))
    relationships = ET.fromstring(source.read(RELS))
    targets = {r.get("Id"): r.get("Target") for r in relationships}
    by_name = {}
    for anchor in original:
        blip = anchor.find(f".//{A}blip")
        if blip is not None:
            by_name[Path(targets[blip.get(R + "embed")]).name] = anchor
    drawing = ET.Element(original.tag, nsmap=original.nsmap)
    used = set()
    # Positions in points, measured within the two merged exercise cells.
    pictures = [("image4.png", 4, 294, 18, 18, 17)]
    for row_y, widths in [(104, (40, 40, 40)), (168, (40, 40, 20))]:
        for left, width in zip((14, 96, 164), widths):
            pictures.append(
                (
                    "image2.png" if width == 40 else "image1.png",
                    4,
                    left,
                    row_y,
                    width,
                    20,
                )
            )
    pictures += [("image3.jpeg", 5, 6, 52, 124, 62), ("image12.png", 5, 6, 150, 91, 62)]
    for line, char, count in [
        (14, 14, 2),
        (16, 5, 2),
        (16, 13, 2),
        (16, 19, 2),
        (18, 5, 1),
        (18, 12, 2),
        (18, 22, 2),
        (20, 8, 2),
    ]:
        pictures.append(
            (
                "image2.png" if count == 2 else "image1.png",
                5,
                char * 11 + count * 2,
                3.6 + (line + 0.5) * 15.95 - 9,
                count * 18,
                18,
            )
        )
    widths = [
        int(float(col.get("width")) * 8 + 5) * 0.75
        for col in sheet.findall(f".//{S}col")[:6]
    ]
    for index, (name, row, left, top, width, height) in enumerate(pictures, 1):
        anchor = deepcopy(by_name[name])
        marker = anchor.find(X + "from")
        col = 2
        while col + 1 < len(widths) and left >= widths[col]:
            left -= widths[col]
            col += 1
        for key, value in (
            ("col", col),
            ("row", row - 1),
            ("colOff", round(left * EMU)),
            ("rowOff", round(top * EMU)),
        ):
            marker.find(X + key).text = str(value)
        for size in (anchor.find(X + "ext"), anchor.find(f".//{A}xfrm/{A}ext")):
            if size is not None:
                size.set("cx", str(round(width * EMU)))
                size.set("cy", str(round(height * EMU)))
        props = anchor.find(f".//{X}cNvPr")
        props.set("id", str(index))
        props.set("name", f"{Path(name).stem} {index}")
        drawing.append(anchor)
        used.add(anchor.find(f".//{A}blip").get(R + "embed"))
    for rel in list(relationships):
        if rel.get("Id") in used:
            name = "xl/media/" + Path(rel.get("Target")).name
            parts[name] = source.read(name)
        else:
            relationships.remove(rel)
    parts[DRAWING] = xml(drawing)
    parts[RELS] = xml(relationships)
    sheet_rels = ET.Element(REL + "Relationships", nsmap={None: REL[1:-1]})
    ET.SubElement(
        sheet_rels,
        REL + "Relationship",
        Id="rId1",
        Type=R[1:-1] + "/drawing",
        Target="../drawings/drawing1.xml",
    )
    parts["xl/worksheets/_rels/sheet1.xml.rels"] = xml(sheet_rels)
    ET.SubElement(sheet, S + "drawing", {R + "id": "rId1"})
    types = ET.fromstring(parts["[Content_Types].xml"])
    for extension, mime in (("png", "image/png"), ("jpeg", "image/jpeg")):
        if not any(node.get("Extension") == extension for node in types):
            ET.SubElement(types, CT + "Default", Extension=extension, ContentType=mime)
    ET.SubElement(
        types,
        CT + "Override",
        PartName="/" + DRAWING,
        ContentType="application/vnd.openxmlformats-officedocument.drawing+xml",
    )
    parts["[Content_Types].xml"] = xml(types)


def main():
    source_path = INPUT / "识字主题分层作业.xlsx"
    with ZipFile(INPUT / OUTPUT.name) as template:
        parts = {name: template.read(name) for name in template.namelist()}
    sheet = ET.fromstring(parts[SHEET])
    styles = ET.fromstring(parts["xl/styles.xml"])
    workbook = load_workbook(source_path, read_only=True)
    try:
        fill_template(sheet, styles, workbook.active)
    finally:
        workbook.close()
    with ZipFile(source_path) as source:
        place_illustrations(parts, source, sheet)
    parts[SHEET] = xml(sheet)
    parts["xl/styles.xml"] = xml(styles)
    with ZipFile(OUTPUT, "w", ZIP_DEFLATED) as output:
        for name, data in parts.items():
            output.writestr(name, data)


if __name__ == "__main__":
    main()
