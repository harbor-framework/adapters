"""Create five linked financial charts in a separate worksheet."""

import sys
from pathlib import Path

from openpyxl import load_workbook
from openpyxl.chart import BarChart, LineChart, Reference
from openpyxl.chart.data_source import AxDataSource, StrRef


def solve(inputs: Path, output: Path):
    (source,) = inputs.glob("*.xlsx")
    book = load_workbook(source)
    data = book["企业财务统计总表"]
    sheet = book.create_sheet("Sheet2")
    columns = {cell.value: cell.column for cell in data[3] if cell.value}
    dates = Reference(data, min_col=columns["报告期"], min_row=4, max_row=data.max_row)
    margins = ("毛利率", "净利率")
    charts = [
        (LineChart, "毛利率和净利率趋势图", margins, "A1"),
        (BarChart, "毛利率和净利率柱形图", margins, "K1"),
        (LineChart, "ROE趋势图", ("净资产收益率(ROE)",), "A20"),
        (LineChart, "资产负债率趋势图", ("资产负债率",), "K20"),
        (
            LineChart,
            "营业收入增长率、净利润增长率趋势图",
            ("营业收入增长率", "净利润增长率"),
            "A39",
        ),
    ]
    for chart_type, title, metrics, anchor in charts:
        chart = chart_type()
        if chart_type is BarChart:
            chart.type = "col"
            chart.grouping = "clustered"
        chart.title = title
        chart.x_axis.title = "报告期"
        chart.y_axis.title = "指标值"
        chart.y_axis.numFmt = "0%"
        chart.x_axis.delete = chart.y_axis.delete = False
        chart.width, chart.height = 16, 8.5
        for metric in metrics:
            chart.add_data(
                Reference(
                    data, min_col=columns[metric], min_row=3, max_row=data.max_row
                ),
                titles_from_data=True,
            )
            chart.series[-1].cat = AxDataSource(strRef=StrRef(f=str(dates)))
        sheet.add_chart(chart, anchor)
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
