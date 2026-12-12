"""Increase the catalogue's retail prices while retaining the original Word runs."""

import sys
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path
from zipfile import ZipFile

from lxml import etree

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
HEADINGS = {"零售价（元）", "标准零售价", "基础零售价（元）", "核算后零售价（元）"} | {
    f"A{i}" for i in range(1, 7)
}


def solve(inputs, output):
    (source,) = inputs.glob("*.docx")
    output.mkdir(parents=True, exist_ok=True)
    with ZipFile(source) as original, ZipFile(output / source.name, "w") as result:
        for member in original.infolist():
            data = original.read(member)
            if member.filename == "word/document.xml":
                root = etree.fromstring(data)
                for table in root.iter(W + "tbl"):
                    columns = []
                    for row in table.findall(W + "tr"):
                        cells = row.findall(W + "tc")
                        runs = [cell.findall(f"{W}p//{W}t") for cell in cells]
                        values = [
                            "".join(node.text or "" for node in nodes).strip() for nodes in runs
                        ]
                        headings = [i for i, value in enumerate(values) if value in HEADINGS]
                        if headings:
                            columns = headings
                            continue
                        for i in columns:
                            if i < len(values) and values[i].isdigit():
                                amount = Decimal(values[i]) * Decimal("1.1")
                                runs[i][0].text = str(
                                    amount.quantize(Decimal(1), rounding=ROUND_HALF_UP)
                                )
                                for node in runs[i][1:]:
                                    node.text = ""
                data = etree.tostring(root, encoding="UTF-8", xml_declaration=True, standalone=True)
            result.writestr(member, data)


if __name__ == "__main__":
    solve(
        *(
            map(Path, sys.argv[1:])
            if len(sys.argv) > 1
            else (Path("/workspace/input"), Path("/workspace/output"))
        )
    )
