"""Populate the summary using the volume and total-weight labels on each sub-sheet."""

import sys
from pathlib import Path

from openpyxl import load_workbook


def solve(inputs, output):
    (source,) = inputs.glob("*.xlsx")
    book = load_workbook(source)
    summary = book["汇总"]
    for index in range(3, summary.max_row + 1):
        rows = list(book[summary.cell(index, 3).value].values)
        (weight_index,) = (i for i, row in enumerate(rows) if "总重量合计" in row)
        weight_row = rows[weight_index]
        weights = [value for value in weight_row if isinstance(value, (int, float))]
        weight = weights[0] if weights else rows[weight_index + 1][weight_row.index("总重量合计")]
        (volume,) = (
            rows[i + 1][j]
            for i, row in enumerate(rows)
            for j, value in enumerate(row)
            if isinstance(value, str) and value.startswith("砼体积(")
        )
        for col, value in ((6, volume), (7, weight)):
            cell = summary.cell(index, col)
            cell.value = value
            cell.number_format = "0.000"
    output.mkdir(parents=True, exist_ok=True)
    book.save(output / source.name)


if __name__ == "__main__":
    solve(
        *(
            map(Path, sys.argv[1:])
            if len(sys.argv) > 1
            else (Path("/workspace/input"), Path("/workspace/output"))
        )
    )
