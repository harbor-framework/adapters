"""Split the front matter from the abstract and apply the reference header rule."""

import sys
from copy import deepcopy
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

from lxml import etree

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
R = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"


def xml(node):
    return etree.tostring(node, encoding="UTF-8", xml_declaration=True, standalone=True)


def solve(inputs, output):
    (source,) = inputs.glob("*.docx")
    with ZipFile(source) as book:
        parts = {name: book.read(name) for name in book.namelist()}
    document = etree.fromstring(parts["word/document.xml"])
    rels = etree.fromstring(parts["word/_rels/document.xml.rels"])
    types = etree.fromstring(parts["[Content_Types].xml"])
    paragraphs = document.findall(".//" + W + "p")
    index = next(i for i, p in enumerate(paragraphs)
                 if "".join("".join(p.itertext()).split()) == "摘要")
    previous = paragraphs[index - 1]
    for br in previous.findall(".//" + W + "br"):
        if br.get(W + "type") == "page":
            br.getparent().remove(br)
    properties = previous.find(W + "pPr")
    if properties is None:
        properties = etree.Element(W + "pPr")
        previous.insert(0, properties)
    first_section = document.find(".//" + W + "sectPr")
    front = deepcopy(first_section)
    properties.append(front)
    different = etree.Element(W + "titlePg")
    grid = front.find(W + "docGrid")
    front.insert(list(front).index(grid) if grid is not None else len(front), different)
    first_section.find(W + "pgNumType").attrib.pop(W + "start", None)

    targets = {r.get("Id"): r for r in rels}
    next_id = max(int(k[3:]) for k in targets if k.startswith("rId") and k[3:].isdigit()) + 1
    next_part = max(int(Path(n).stem[6:]) for n in parts if n.startswith("word/header")
                    and Path(n).stem[6:].isdigit()) + 1
    for i, ref in enumerate(front.findall(W + "headerReference")):
        if ref.get(W + "type") == "first":
            continue  # The original has a separate empty cover header.
        old = targets[ref.get(R + "id")]
        new = deepcopy(old)
        filename = f"header{next_part+i}.xml"
        new.set("Id", f"rId{next_id+i}")
        new.set("Target", filename)
        ref.set(R + "id", new.get("Id"))
        rels.append(new)
        hdr = etree.fromstring(parts["word/" + old.get("Target")])
        for bottom in hdr.findall(".//" + W + "pBdr/" + W + "bottom"):
            bottom.set(W + "val", "none")
            bottom.set(W + "sz", "0")
        parts["word/" + filename] = xml(hdr)
        kind = next(n for n in types if n.get("PartName") == "/word/" + old.get("Target"))
        entry = deepcopy(kind)
        entry.set("PartName", "/word/" + filename)
        types.append(entry)
    for rel in targets.values():
        if not rel.get("Type", "").endswith("/header"):
            continue
        name = "word/" + rel.get("Target")
        hdr = etree.fromstring(parts[name])
        for bottom in hdr.findall(".//" + W + "pBdr/" + W + "bottom"):
            # Published Word equivalent of the two unequal strokes in the supplied PDF.
            bottom.set(W + "val", "thinThickMediumGap")
            bottom.set(W + "sz", "18")
        parts[name] = xml(hdr)
    parts["word/document.xml"] = xml(document)
    parts["word/_rels/document.xml.rels"] = xml(rels)
    parts["[Content_Types].xml"] = xml(types)
    output.mkdir(parents=True, exist_ok=True)
    with ZipFile(output / source.name, "w", ZIP_DEFLATED) as book:
        for name, data in parts.items():
            book.writestr(name, data)


if __name__ == "__main__":
    solve(*(map(Path, sys.argv[1:]) if len(sys.argv) > 1 else
            (Path("/workspace/input"), Path("/workspace/output"))))
