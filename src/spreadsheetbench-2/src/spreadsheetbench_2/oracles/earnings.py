"""Add editable EPS charts and a combined export of the two charts."""

from contextlib import closing
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

from openpyxl import load_workbook
from openpyxl.chart import BarChart, LineChart, Reference
from openpyxl.chart.data_source import AxDataSource, NumData, NumVal, StrData, StrRef, StrVal
from openpyxl.chart.label import DataLabel, DataLabelList
from openpyxl.chart.legend import LegendEntry
from openpyxl.chart.marker import DataPoint, Marker
from openpyxl.chart.series import SeriesLabel
from openpyxl.chart.text import RichText
from openpyxl.drawing.text import CharacterProperties, Paragraph, ParagraphProperties, RichTextProperties
from PIL import Image


FIRST = 51
LAST = 71
BASE = 40
SPAN = 41
GOLD = "E5A936"
BLUE = "235894"
RED = "922833"
GREEN = "237052"


def linked_series(chart, sheet, column, categories, label, values):
    ref = Reference(sheet, min_col=column, min_row=FIRST, max_row=LAST)
    chart.add_data(ref)
    series = chart.series[-1]
    series.title = SeriesLabel(v=label)
    series.cat = AxDataSource(strRef=StrRef(
        f=str(Reference(sheet, min_col=2, min_row=FIRST, max_row=LAST)),
        strCache=StrData(ptCount=len(categories), pt=[StrVal(idx=i, v=v) for i, v in enumerate(categories)]),
    ))
    series.val.numRef.numCache = NumData(
        ptCount=len(values), pt=[NumVal(idx=i, v=v) for i, v in enumerate(values)],
    )
    return series


def style_marker(series, name, color, size):
    series.marker = Marker(symbol=name, size=size)
    series.marker.graphicalProperties.solidFill = color
    series.marker.graphicalProperties.line.solidFill = color


def value_label(position, number_format, color, positions=()):
    options = {"numFmt": number_format, "showVal": True, "showLegendKey": False,
               "showSerName": False, "showCatName": False, "showPercent": False, "showBubbleSize": False}
    style = RichText(p=[Paragraph(pPr=ParagraphProperties(
        defRPr=CharacterProperties(solidFill=color, sz=1000),
    ))])
    overrides = [DataLabel(idx=index, dLblPos=value, txPr=style, **options)
                 for index, value in enumerate(positions) if value != position]
    return DataLabelList(dLblPos=position, dLbl=overrides, txPr=style, **options)


def rotate_quarters(axis):
    axis.txPr = RichText(bodyPr=RichTextProperties(rot=-1800000), p=[
        Paragraph(pPr=ParagraphProperties(defRPr=CharacterProperties(sz=1000))),
    ])


def float_chart(sheet, periods, after, mean, price, baselines, spans):
    chart = BarChart()
    chart.title = "Quarterly Price Impact Analysis"
    chart.type = "col"
    chart.grouping = "stacked"
    chart.overlap = 100
    chart.gapWidth = 60
    chart.width, chart.height = 38, 16
    chart.x_axis.title = None
    chart.x_axis.axPos = "b"
    chart.x_axis.tickLblPos = "low"
    rotate_quarters(chart.x_axis)
    chart.x_axis.delete = False
    chart.y_axis.title = "EPS"
    chart.y_axis.scaling.min, chart.y_axis.scaling.max = 0, 4
    chart.y_axis.majorUnit = 0.5
    chart.y_axis.numFmt = "0.0"
    chart.y_axis.axPos = "l"
    chart.y_axis.crosses = "min"
    chart.y_axis.crossBetween = "between"
    chart.y_axis.delete = False
    base = linked_series(chart, sheet, BASE, periods, "Floating column base", baselines)
    base.graphicalProperties.noFill = True
    base.graphicalProperties.line.noFill = True
    differential = linked_series(chart, sheet, SPAN, periods, "Differential", spans)
    differential.graphicalProperties.solidFill = GOLD
    differential.graphicalProperties.line.solidFill = "A96A16"

    endpoints = LineChart()
    endpoints.x_axis, endpoints.y_axis = chart.x_axis, chart.y_axis
    actual = linked_series(endpoints, sheet, 4, periods, sheet["D50"].value, after)
    actual.graphicalProperties.line.solidFill = BLUE
    actual.graphicalProperties.line.width = 28575
    actual.smooth = False
    style_marker(actual, "circle", BLUE, 5)
    actual_positions = ["t" if a >= m else "b" for a, m in zip(after, mean, strict=True)]
    actual.dLbls = value_label("t", "0.00", BLUE, actual_positions)
    expected = linked_series(endpoints, sheet, 5, periods, sheet["E50"].value, mean)
    expected.graphicalProperties.line.noFill = True
    expected.smooth = False
    style_marker(expected, "diamond", RED, 5)
    mean_positions = ["b" if a >= m else "t" for a, m in zip(after, mean, strict=True)]
    expected.dLbls = value_label("b", "0.00", RED, mean_positions)
    chart += endpoints

    market = LineChart()
    market.x_axis = chart.x_axis
    market.y_axis.axId = 200
    market.y_axis.axPos = "r"
    market.y_axis.crosses = "max"
    market.y_axis.crossAx = chart.x_axis.axId
    market.y_axis.crossBetween = "between"
    market.y_axis.scaling.min, market.y_axis.scaling.max = 0, 400
    market.y_axis.majorUnit = 50
    market.y_axis.majorGridlines = None
    market.y_axis.title = "Price"
    quote = linked_series(market, sheet, 14, periods, sheet["N50"].value, price)
    quote.graphicalProperties.line.solidFill = GREEN
    quote.graphicalProperties.line.width = 28575
    quote.smooth = False
    positions = [
        "r" if min(abs(quote / 100 - actual), abs(quote / 100 - expected)) < 0.19 else "t"
        for quote, actual, expected in zip(price, after, mean, strict=True)
    ]
    quote.dLbls = value_label("t", "0.00", GREEN, positions)
    chart += market
    chart.legend.position = "b"
    chart.legend.legendEntry = [LegendEntry(idx=0, delete=True)]
    return chart


def impact_chart(sheet, periods, impact):
    chart = BarChart()
    chart.type = "col"
    chart.title = "Earnings Per Share: Actual vs. Estimated Performance"
    chart.width, chart.height = 38, 15
    chart.gapWidth = 58
    chart.y_axis.title = "Price Impact (%)"
    chart.y_axis.scaling.min, chart.y_axis.scaling.max = -0.25, 0.15
    chart.y_axis.majorUnit = 0.05
    chart.y_axis.numFmt = "0%"
    chart.x_axis.axPos = "b"
    chart.x_axis.tickLblPos = "low"
    rotate_quarters(chart.x_axis)
    chart.legend.position = "b"
    series = linked_series(chart, sheet, 13, periods, sheet["M50"].value, impact)
    for idx, value in enumerate(impact):
        p = DataPoint(idx=idx)
        p.graphicalProperties.solidFill = BLUE if value >= 0 else "BC5A50"
        p.graphicalProperties.line.noFill = True
        series.dPt.append(p)
    series.dLbls = value_label("outEnd", "0.0%;-0.0%", "203B54")
    return chart


def export_preview(workbook, destination):
    with TemporaryDirectory(prefix="ssb2-eps-charts-") as scratch:
        folder = Path(scratch)
        subprocess.run([
            "/usr/bin/python3", "/opt/ssb2/office.py", "charts", str(workbook), str(folder),
        ], check=True)
        files = sorted(folder.glob("chart-*.png"))
        if len(files) != 2:
            raise ValueError(f"Expected two chart exports, got {len(files)}")
        charts = []
        for file in files:
            with Image.open(file) as chart:
                charts.append(chart.convert("RGB"))
        padding = 24
        width = max(chart.width for chart in charts) + 2 * padding
        height = sum(chart.height for chart in charts) + 3 * padding
        preview = Image.new("RGB", (width, height), "white")
        y = padding
        for chart in charts:
            preview.paste(chart, ((width - chart.width) // 2, y))
            y += chart.height + padding
        preview.save(destination)


def solve(source=Path("/workspace/input.xlsx"), output=Path("/workspace/output")):
    with closing(load_workbook(source)) as book:
        sheet = book["Surprise"]
        rows = list(sheet.iter_rows(min_row=FIRST, max_row=LAST, max_col=14, values_only=True))
        periods, after, mean, impact, price = ([row[column] for row in rows] for column in (1, 3, 4, 12, 13))
        baselines = [min(a, b) for a, b in zip(after, mean, strict=True)]
        spans = [abs(a - b) for a, b in zip(after, mean, strict=True)]
        sheet.cell(FIRST - 1, BASE, "Floating column base")
        sheet.cell(FIRST - 1, SPAN, "Differential magnitude")
        for row in range(FIRST, LAST + 1):
            sheet.cell(row, BASE, f"=MIN(D{row},E{row})")
            sheet.cell(row, SPAN, f"=ABS(D{row}-E{row})")
        sheet.add_chart(float_chart(sheet, periods, after, mean, price, baselines, spans), "B77")
        sheet.add_chart(impact_chart(sheet, periods, impact), "B113")
        output.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(prefix="ssb2-eps-", dir=output) as scratch:
            stage = Path(scratch)
            xlsx, png = stage / "answer.xlsx", stage / "answer.png"
            book.save(xlsx)
            export_preview(xlsx, png)
            xlsx.replace(output / xlsx.name)
            png.replace(output / png.name)


if __name__ == "__main__":
    solve(*(Path(arg) for arg in sys.argv[1:]))
