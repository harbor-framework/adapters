"""Plot each closed-ended question with the requested editable chart type."""

import re
import sys
from pathlib import Path

from openpyxl import load_workbook
from openpyxl.chart import BarChart, PieChart, Reference
from openpyxl.chart.data_source import AxDataSource, StrRef
from openpyxl.chart.label import DataLabelList
from openpyxl.drawing.spreadsheet_drawing import AnchorMarker, TwoCellAnchor

PIES = {6, 7, 10, 11, 12, 16}


def solve(inputs, output):
    (file,) = inputs.glob("*.xlsx")
    book = load_workbook(file)
    sheet = book.active
    for row in range(1, sheet.max_row + 1):
        heading = sheet.cell(row, 1).value
        match = re.match(r"第(\d+)题", str(heading))
        if not match or sheet.cell(row + 1, 1).value != "选项":
            continue
        first = row + 2
        last = first
        while last <= sheet.max_row and sheet.cell(last, 1).value not in (None, "本题有效填写人次"):
            count = sheet.cell(last, 2)
            count.value = int(count.value)
            last += 1
        if last == first:
            raise ValueError(f"No option totals for {heading}")
        if int(match[1]) in PIES:
            chart = PieChart()
            chart.dataLabels = DataLabelList()
            chart.dataLabels.showPercent = True
            chart.dataLabels.showVal = False
            chart.legend.position = "r"
        else:
            chart = BarChart()
            chart.type = "bar"
            chart.legend = None
            chart.y_axis.title = "小计（人次）"
        chart.title = heading
        chart.add_data(Reference(sheet, min_col=2, min_row=first, max_row=last - 1))
        chart.series[0].cat = AxDataSource(
            strRef=StrRef(f=str(Reference(sheet, min_col=1, min_row=first, max_row=last - 1)))
        )
        for index in range(first, last):
            height = sheet.row_dimensions[index].height or sheet.sheet_format.defaultRowHeight
            sheet.row_dimensions[index].height = max(height, 165 / (last - first))
        chart.anchor = TwoCellAnchor(
            _from=AnchorMarker(col=4, row=first - 1), to=AnchorMarker(col=20, row=last - 1)
        )
        sheet.add_chart(chart)
    output.mkdir(parents=True, exist_ok=True)
    book.save(output / file.name)


if __name__ == "__main__":
    solve(
        *(
            map(Path, sys.argv[1:])
            if len(sys.argv) > 1
            else (Path("/workspace/input"), Path("/workspace/output"))
        )
    )
