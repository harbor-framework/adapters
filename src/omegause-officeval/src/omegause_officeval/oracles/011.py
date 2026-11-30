"""Rejoin the two halves of the course-planning table."""

import sys
from pathlib import Path
from zipfile import ZipFile

from lxml import etree

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"


def solve(inputs, output):
    (source,) = inputs.glob("*.docx")
    output.mkdir(parents=True, exist_ok=True)
    with ZipFile(source) as original, ZipFile(output / source.name, "w") as result:
        for member in original.infolist():
            data = original.read(member)
            if member.filename == "word/document.xml":
                document = etree.fromstring(data)
                body = document.find(W + "body")
                (top,) = (
                    table
                    for table in body.findall(W + "tbl")
                    if "".join(table.itertext()).startswith("学情分析")
                )
                bottom = top.getnext()
                if bottom.tag != W + "tbl" or "教学创新点" not in "".join(
                    bottom.itertext()
                ):
                    raise ValueError(
                        "Could not locate the second half of the planning table"
                    )
                top.extend(bottom.findall(W + "tr"))
                body.remove(bottom)
                data = etree.tostring(
                    document, encoding="UTF-8", xml_declaration=True, standalone=True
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
