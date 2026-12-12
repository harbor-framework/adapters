"""Build the editable Service Area forecast dashboard and its default view."""

from itertools import accumulate
from pathlib import Path
import sys

import matplotlib

matplotlib.use("Agg")

import matplotlib.pyplot as plt
from matplotlib.patches import FancyBboxPatch
from matplotlib.ticker import FuncFormatter, MultipleLocator
from openpyxl import load_workbook
from openpyxl.chart import LineChart, Reference
from openpyxl.chart.data_source import AxDataSource, StrData, StrRef, StrVal
from openpyxl.chart.label import DataLabel, DataLabelList
from openpyxl.styles import Font, PatternFill
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.datavalidation import DataValidation


QUARTERS = ("Qtr 1", "Qtr 2", "Qtr 3", "Qtr 4")
SERIES = ("Blue", "Green", "Blue & Green", "Original")
CURRENCY = '"£"#,##0'
SELECTOR = "$B$24"
QUARTERLY_HEADER = 26
CUMULATIVE_HEADER = 33
PREVIEW_STYLES = (("#0062A8", "o"), ("#1C7846", "s"), ("#AD4B0C", "^"), ("#69368A", "D"))


def add_chart(sheet, title, header_row, anchor):
    chart = LineChart()
    chart.title = title
    chart.title.overlay = False
    chart.legend.position = "b"
    chart.legend.overlay = False
    chart.grouping = "standard"
    chart.width, chart.height = 30, 15
    chart.x_axis.tickLblPos = "low"
    chart.y_axis.scaling.min = 0
    chart.y_axis.number_format = CURRENCY
    data = Reference(sheet, min_col=2, max_col=5, min_row=header_row, max_row=header_row + 4)
    labels = Reference(sheet, min_col=1, min_row=header_row + 1, max_row=header_row + 4)
    chart.add_data(data, titles_from_data=True)
    styles = (
        ("006ABB", "circle", 10, "b"),
        ("18844D", "square", 7, "l"),
        ("C55210", "triangle", 7, "t"),
        ("7345A7", "diamond", 8, "t"),
    )
    quarter_chart = header_row == QUARTERLY_HEADER
    label_points = ((0, 1, 2, 3), (0, 2), (0, 2), (0, 1, 2, 3)) if quarter_chart else (
        (0, 1, 2, 3), (2, 3), (2, 3), (0, 1, 2, 3),
    )
    label_content = dict(showLegendKey=False, showCatName=False, showSerName=False, showPercent=False,
                         showBubbleSize=False)
    for series, (color, marker, size, label_position), shown in zip(chart.series, styles, label_points):
        series.cat = AxDataSource(strRef=StrRef(f=str(labels), strCache=StrData(
            ptCount=len(QUARTERS), pt=[StrVal(idx=i, v=q) for i, q in enumerate(QUARTERS)],
        )))
        series.smooth = False
        series.graphicalProperties.line.solidFill = color
        series.graphicalProperties.line.width = 31750
        series.marker.symbol, series.marker.size = marker, size
        series.marker.graphicalProperties.solidFill = color
        series.marker.graphicalProperties.line.solidFill = color
        hidden = [DataLabel(idx=i, showVal=False, **label_content) for i in range(4) if i not in shown]
        series.dLbls = DataLabelList(dLbl=hidden, showVal=True, numFmt=CURRENCY,
                                    dLblPos=label_position, **label_content)
    if quarter_chart:
        chart.series[0].dLbls.dLbl.append(DataLabel(idx=3, dLblPos="r", showVal=True, **label_content))
    sheet.add_chart(chart, anchor)


def draw_preview(chart, title, values, limit, tick):
    chart.set_title(title, fontsize=25, fontweight="bold", loc="center", pad=45)
    chart.set_ylim(-0.03 * limit, limit)
    chart.set_xlim(-0.40, 3.43)
    chart.set_xticks(range(4), QUARTERS, fontsize=12)
    chart.yaxis.set_major_locator(MultipleLocator(tick))
    chart.yaxis.set_major_formatter(FuncFormatter(lambda value, _: f"£{value:,.0f}"))
    chart.tick_params(axis="y", labelsize=11)
    chart.set_axisbelow(True)
    chart.grid(axis="y", color="#D4DFE7")
    chart.spines[["top", "right"]].set_visible(False)
    chart.axhline(0, color="#7691A8", linewidth=0.9)

    # Separate labels for the low-value lines while keeping each marker at its source value.
    offsets = ((-15, 13), (17, -10), (18, 24), (0, 12))
    for name, row, (color, marker), offset in zip(SERIES, values, PREVIEW_STYLES, offsets, strict=True):
        chart.plot(row, label=name, color=color, marker=marker, lw=2.9, ms=8.3,
                   markeredgecolor="white", markeredgewidth=0.6)
        for index, value in enumerate(row):
            dx, dy = offset
            if name == "Green" and value == 0:
                dx, dy = 18, 8
            if index == 3 and name != "Original":
                dx = -dx
            if title == "Cumulative" and name == "Green":
                dx, dy = (-33 if index == 3 else 34), 9
            if title == "Cumulative" and index == 0 and name == "Original":
                dx, dy = 0, 26
            if title == "Cumulative" and index == 0 and name == "Blue & Green":
                dx, dy = 37, 26
            rounded = round(value / 10000) * 10000
            leader = {"arrowstyle": "-", "color": color, "linewidth": 0.6, "shrinkA": 2, "shrinkB": 4}
            chart.annotate(
                f"£{rounded:,.0f}", (index, value), xytext=(dx, dy), textcoords="offset points",
                ha="center", va="center", fontsize=10.6, color=color, fontweight="bold",
                arrowprops=leader if abs(dx) + abs(dy) > 13 else None,
                bbox={"boxstyle": "round,pad=.12", "fc": "white", "ec": "none", "alpha": 0.92}, zorder=8,
            )
    chart.legend(loc="lower center", bbox_to_anchor=(0.5, 1.025), ncols=4, frameon=True,
                 framealpha=1, edgecolor="#D4DFE7", fontsize=12, columnspacing=2)


def export_preview(quarterly, destination):
    cumulative = [list(accumulate(series)) for series in quarterly]
    fig, axes = plt.subplots(2, 1, figsize=(12.6, 12.7), facecolor="#F3F6FA")
    fig.suptitle("Forecasting Summary Data — Service Area B", fontsize=16, fontweight="bold", y=0.983)
    draw_preview(axes[0], "By Quarter", quarterly, 6_000_000, 1_000_000)
    draw_preview(axes[1], "Cumulative", cumulative, 15_000_000, 2_500_000)
    fig.subplots_adjust(left=0.145, right=0.947, bottom=0.078, top=0.865, hspace=0.53)
    for chart in axes:
        box = chart.get_position()
        panel = FancyBboxPatch((0.038, box.y0 - 0.042), 0.936, box.height + 0.133,
                               boxstyle="round,pad=0.003,rounding_size=0.008",
                               transform=fig.transFigure, edgecolor="#9BAFBF",
                               facecolor="white", zorder=-1, linewidth=1.15)
        fig.add_artist(panel)
    fig.text(0.136, 0.03, "Point labels rounded to the nearest £10,000", fontsize=9, color="#456071")
    fig.savefig(destination, dpi=145)
    plt.close(fig)


def solve(source=Path("/workspace/input.xlsx"), output=Path("/workspace/output")):
    book = load_workbook(source)
    sheet = book["Forecasting Summary Data"]
    columns = {(quarter.value, label.value): get_column_letter(quarter.column)
               for quarter, label in zip(sheet[4], sheet[5])
               if quarter.value in QUARTERS and label.value in SERIES}
    if columns.keys() != {(quarter, series) for quarter in QUARTERS for series in SERIES}:
        raise ValueError("The source sheet is missing a quarter or forecast series")
    first = 6
    total = next(cell.row for cell in sheet["A"][first - 1:] if cell.value == "Total")
    choices = [cell.value for cell in sheet["A"][first - 1:total - 1] if cell.value]
    if "B" not in choices:
        raise ValueError("The source sheet is missing Service Area B")
    selected = [row for row in range(first, total) if sheet[f"A{row}"].value == "B"]
    quarterly = [
        [sum(sheet[f"{columns[quarter, series]}{row}"].value or 0 for row in selected) for quarter in QUARTERS]
        for series in SERIES
    ]
    sheet["A24"], sheet["B24"] = "Service Area", "B"
    sheet["B24"].fill = PatternFill("solid", fgColor="FFE79C")
    options = DataValidation(type="list", formula1='"' + ",".join(choices) + '"', showErrorMessage=True)
    sheet.add_data_validation(options)
    options.add(sheet["B24"])

    headings = ((QUARTERLY_HEADER, "Quarter"), (CUMULATIVE_HEADER, "Quarter (Cum)"))
    for row, quarter_label in headings:
        for col, label in enumerate((quarter_label, *SERIES), 1):
            cell = sheet.cell(row, col, label)
            cell.fill = PatternFill("solid", fgColor="20466B")
            cell.font = Font(color="FFFFFF", bold=True)
    areas = f"$A${first}:$A${total - 1}"
    for offset, quarter in enumerate(QUARTERS, 1):
        quarterly_row = QUARTERLY_HEADER + offset
        cumulative_row = CUMULATIVE_HEADER + offset
        sheet.cell(quarterly_row, 1, quarter)
        sheet.cell(cumulative_row, 1, quarter)
        for col, name in enumerate(SERIES, 2):
            src = columns[(quarter, name)]
            value_range = f"${src}${first}:${src}${total - 1}"
            series_col = get_column_letter(col)
            formulas = (
                (quarterly_row, f'=SUMIFS({value_range},{areas},{SELECTOR},{areas},"<>")'),
                (cumulative_row, f"=SUM({series_col}${QUARTERLY_HEADER + 1}:{series_col}{quarterly_row})"),
            )
            for row, formula in formulas:
                sheet.cell(row, col, formula).number_format = CURRENCY

    sheet.column_dimensions["B"].width = 16
    book.calculation.calcMode = "auto"
    book.calculation.fullCalcOnLoad = True
    add_chart(sheet, "By Quarter", QUARTERLY_HEADER, "G23")
    add_chart(sheet, "Cumulative", CUMULATIVE_HEADER, "G55")
    output.mkdir(parents=True, exist_ok=True)
    book.save(output / "answer.xlsx")
    book.close()
    export_preview(quarterly, output / "answer.png")


if __name__ == "__main__":
    solve(*(Path(arg) for arg in sys.argv[1:]))
