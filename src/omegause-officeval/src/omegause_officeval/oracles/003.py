"""Put each line of the meeting minutes in a separate ruled table row."""

import sys
import unicodedata
from copy import deepcopy
from pathlib import Path
from zipfile import ZipFile

from lxml import etree

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
SPACE = "{http://www.w3.org/XML/1998/namespace}space"


def lines(paragraph, width):
    style = paragraph.find(W + "pPr")
    line = etree.Element(W + "p")
    if style is not None:
        line.append(deepcopy(style))
    empty = deepcopy(line)
    used = 0
    for run in paragraph.findall(W + "r"):
        props = run.find(W + "rPr")
        size = run.find(W + "rPr/" + W + "sz")
        twips = 10 * int(size.get(W + "val")) if size is not None else 210
        for token in run:
            if token.tag not in (W + "t", W + "br", W + "cr", W + "tab"):
                continue
            if token.tag == W + "t":
                text = token.text or ""
            else:
                text = "\t" if token.tag == W + "tab" else "\n"
            out = None
            for char in text:
                advance = (
                    1 if unicodedata.east_asian_width(char) in ("F", "W") else 0.5
                ) * twips
                if char == "\n" or used + advance > width:
                    if "".join(line.itertext()).strip():
                        yield line
                    line, used, out = deepcopy(empty), 0, None
                    if char == "\n":
                        continue
                if out is None:
                    span = etree.SubElement(line, W + "r")
                    if props is not None:
                        span.append(deepcopy(props))
                    out = etree.SubElement(span, W + "t")
                    out.set(SPACE, "preserve")
                out.text = (out.text or "") + char
                used += advance
    if "".join(line.itertext()).strip():
        yield line


def solve(inputs, output):
    (source,) = inputs.glob("*.docx")
    output.mkdir(parents=True, exist_ok=True)
    with ZipFile(source) as original, ZipFile(output / source.name, "w") as result:
        for member in original.infolist():
            data = original.read(member)
            if member.filename == "word/document.xml":
                root = etree.fromstring(data)
                body = root.find(W + "body")
                (table,) = body.findall(W + "tbl")
                section = body.find(W + "sectPr")
                margins = section.find(W + "pgMar")
                width = int(section.find(W + "pgSz").get(W + "w")) - sum(
                    int(margins.get(W + edge)) for edge in ("left", "right")
                )
                first_row = table.find(W + "tr")
                model = deepcopy(first_row)
                cell = model.find(W + "tc")
                for p in cell.findall(W + "p"):
                    cell.remove(p)
                cell.find(W + "tcPr/" + W + "tcW").set(W + "w", str(width))
                for edge in cell.find(W + "tcPr/" + W + "tcBorders"):
                    if edge.tag in (W + "top", W + "bottom"):
                        edge.set(W + "val", "single")
                        edge.set(W + "sz", "2")
                        edge.set(W + "color", "231F20")
                table.find(W + "tblPr/" + W + "tblW").set(W + "w", str(width))
                table.find(W + "tblGrid/" + W + "gridCol").set(W + "w", str(width))
                paragraphs = table.findall(".//" + W + "p")
                for row in table.findall(W + "tr"):
                    table.remove(row)
                for paragraph in paragraphs:
                    for piece in lines(paragraph, width - 216):
                        row = deepcopy(model)
                        row.find(W + "tc").append(piece)
                        table.append(row)
                for neighbor in (table.getprevious(), table.getnext()):
                    if (
                        neighbor.tag == W + "p"
                        and not "".join(neighbor.itertext()).strip()
                    ):
                        body.remove(neighbor)
                data = etree.tostring(
                    root, encoding="UTF-8", xml_declaration=True, standalone=True
                )
            result.writestr(member, data)


if __name__ == "__main__":
    solve(
        *(
            map(Path, sys.argv[1:])
            if len(sys.argv) > 1
            else (Path("/workspace/input"), Path("/workspace/output"))
        )
    )
