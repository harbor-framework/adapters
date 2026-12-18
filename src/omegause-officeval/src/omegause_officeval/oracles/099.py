"""Add an editable pie chart to the right of each requested survey question."""

import re
import sys
from pathlib import Path

from openpyxl import load_workbook
from openpyxl.chart import PieChart, Reference
from openpyxl.chart.data_source import AxDataSource, StrRef
from openpyxl.chart.label import DataLabelList
from openpyxl.chart.series import DataPoint
from openpyxl.drawing.spreadsheet_drawing import AnchorMarker, TwoCellAnchor

PALETTE = ("307D80", "F0A34A", "6299CA", "BB688D", "78A965", "B49A68", "8974BC", "54738B")


def solve(inputs, output):
    (source,) = inputs.glob("*.xlsx")
    book = load_workbook(source)
    sheet = book.active
    output.mkdir(parents=True, exist_ok=True)
    for row in range(1, sheet.max_row + 1):
        heading = sheet.cell(row, 1).value
        match = re.match(r"第(\d+)题", str(heading))
        if not match or int(match[1]) < 4:
            continue
        first = row + 2
        last = first
        while last <= sheet.max_row and sheet.cell(last, 1).value not in (None, "本题有效填写人次"):
            count = sheet.cell(last, 2)
            count.value = int(count.value)
            last += 1
        if last == first:
            raise ValueError(f"No survey responses under {heading}")
        chart = PieChart()
        chart.title = heading
        chart.legend.position = "r"
        chart.add_data(Reference(sheet, min_col=2, min_row=first, max_row=last - 1))
        series = chart.series[0]
        series.cat = AxDataSource(
            strRef=StrRef(f=str(Reference(sheet, min_col=1, min_row=first, max_row=last - 1)))
        )
        series.data_points = [DataPoint(idx=i) for i in range(last - first)]
        for i, point in enumerate(series.data_points):
            point.graphicalProperties.solidFill = PALETTE[i % len(PALETTE)]
        chart.dataLabels = DataLabelList()
        chart.dataLabels.showPercent = True
        chart.dataLabels.showVal = False
        chart.dataLabels.showCatName = False
        chart.dataLabels.showSerName = False
        # Reserve enough space for the chart without overlapping the next question.
        for index in range(row, last + 1):
            height = sheet.row_dimensions[index].height or sheet.sheet_format.defaultRowHeight
            sheet.row_dimensions[index].height = max(height, 144 / (last - row + 1))
        chart.anchor = TwoCellAnchor(
            _from=AnchorMarker(col=3, row=row - 1), to=AnchorMarker(col=9, row=last)
        )
        sheet.add_chart(chart)
    book.save(output / source.name)


if __name__ == "__main__":
    solve(
        *(
            map(Path, sys.argv[1:])
            if len(sys.argv) > 1
            else (Path("/workspace/input"), Path("/workspace/output"))
        )
    )
