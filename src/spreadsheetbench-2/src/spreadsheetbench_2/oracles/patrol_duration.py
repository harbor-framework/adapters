"""Summarize daily patrol durations and build an editable dual-axis chart."""
import re
import sys
from contextlib import closing
from datetime import datetime, time
from pathlib import Path
from statistics import mean

from openpyxl import load_workbook
from openpyxl.chart import BarChart, LineChart, Reference
from openpyxl.chart.data_source import AxDataSource, NumData, NumVal, StrData, StrRef, StrVal
from openpyxl.formatting.rule import FormulaRule
from openpyxl.styles import Font, PatternFill
from openpyxl.utils.cell import get_column_letter, quote_sheetname


GRAPH = "Graph Average Patrol Time"
MINUTES_PER_DAY = 1440
DURATION_FORMAT = "[h]:mm"
COLORS = ("2468A4", "DE792B", "428450", "A8B0B7")
DATE_HEADING = re.compile(r"(\d{1,2})(?:st|nd|rd|th)\s+([A-Za-z]+)\s+(\d{4})")


def numeric_minutes(value):
    if isinstance(value, time):
        return value.hour * 60 + value.minute + value.second / 60
    if isinstance(value, str):
        hours, minutes = map(int, value.split(":"))
        return hours * 60 + minutes
    raise ValueError(f"Invalid source duration {value!r}")


def minute_formula(address):
    time_value = f"IF(ISNUMBER({address}),{address},TIMEVALUE({address}))"
    return f'IF({address}="","",IFERROR(ROUND({MINUTES_PER_DAY}*{time_value},6),""))'


def fill_summary(data, graph, cached):
    graph["A2"] = "Date"
    headings = ("Average Patrol Time", "Ideal Average Time", "Avg. Excess Duration", "Count Above Average")
    for row, text in enumerate(headings, start=3):
        graph.cell(row, 1, text)
    orange = PatternFill("solid", fgColor="FCE3C7")
    red = Font(color="C62127")
    dates, averages, excesses, counts = [], [], [], []
    for index, row in enumerate(range(5, cached.max_row + 1, 5), start=2):
        heading = cached.cell(row - 3, 3).value
        match = DATE_HEADING.search(str(heading))
        if match is None:
            raise ValueError(f"Missing patrol date above row {row}")
        date = datetime.strptime(" ".join(match.groups()), "%d %B %Y").strftime("%d-%b")
        durations = [numeric_minutes(cached.cell(row, col).value) for col in range(3, 20)]
        daily_average = mean(durations)
        above = [minutes for minutes in durations if minutes > daily_average]
        dates.append(date)
        averages.append(daily_average / MINUTES_PER_DAY)
        excesses.append(mean(above) / MINUTES_PER_DAY if above else 0)
        counts.append(len(above))

        helper = 30 + index
        for col in range(3, 20):
            cell = f"Data!{get_column_letter(col)}{row}"
            graph.cell(helper, col - 1, f"={minute_formula(cell)}")
        graph.row_dimensions[helper].hidden = True
        daily = f"{quote_sheetname(GRAPH)}!$B${helper}:$R${helper}"
        data.cell(row - 1, 20, "Average")
        data.cell(row - 1, 21, "Avg. Excess Duration")
        data.cell(row, 20, f"=IFERROR(AVERAGE({daily}),0)").number_format = '0.00" min"'
        data.cell(row, 21, f'=IFERROR(AVERAGEIF({daily},">"&T{row}),0)').number_format = '0.00" min"'
        start = f"C${row}"
        condition = f'IFERROR(AND({start}<>"",{minute_formula(start)}>$T${row}),FALSE)'
        data.conditional_formatting.add(f"C{row - 2}:S{row}", FormulaRule(formula=[condition], fill=orange))
        data.conditional_formatting.add(f"C{row}:S{row}", FormulaRule(formula=[condition], font=red))

        graph.cell(2, index, date)
        graph.cell(3, index, f"=Data!T{row}/{MINUTES_PER_DAY}").number_format = DURATION_FORMAT
        graph.cell(4, index, "=TIME(0,30,0)").number_format = DURATION_FORMAT
        graph.cell(5, index, f"=Data!U{row}/{MINUTES_PER_DAY}").number_format = DURATION_FORMAT
        graph.cell(6, index, f'=COUNTIF({daily},">"&Data!T{row})')
    data.column_dimensions["T"].width = 16
    data.column_dimensions["U"].width = 22
    graph.column_dimensions["A"].width = 23
    return dates, averages, [30 / MINUTES_PER_DAY] * len(dates), excesses, counts


def make_chart(sheet, data):
    dates, average, target, excess, count = data
    lines, bars = LineChart(), BarChart()
    lines.title, lines.y_axis.title = "Patrol Duration Overview", "Patrol duration"
    lines.x_axis.title = "Date"
    lines.width, lines.height = 29, 15
    lines.legend.position = "b"
    lines.y_axis.scaling.min, lines.y_axis.scaling.max = 0, 80 / MINUTES_PER_DAY
    lines.y_axis.majorUnit = 10 / MINUTES_PER_DAY
    lines.y_axis.numFmt = DURATION_FORMAT
    bars.x_axis = lines.x_axis
    bars.y_axis.axId, bars.y_axis.axPos = 200, "r"
    bars.y_axis.crosses = "max"
    bars.y_axis.crossAx = lines.x_axis.axId
    bars.y_axis.scaling.min, bars.y_axis.scaling.max = 0, 10
    bars.y_axis.majorUnit = 1
    bars.y_axis.title = "Count Above Average"
    bars.y_axis.majorGridlines = None
    categories = Reference(sheet, min_col=2, max_col=len(dates) + 1, min_row=2)
    for index, values in enumerate((average, target, excess, count)):
        chart = lines if index < 3 else bars
        values_ref = Reference(sheet, min_col=1, max_col=len(dates) + 1, min_row=index + 3)
        chart.add_data(values_ref, from_rows=True, titles_from_data=True)
        series = chart.series[-1]
        series.cat = AxDataSource(strRef=StrRef(f=str(categories), strCache=StrData(
            ptCount=len(dates), pt=[StrVal(idx=i, v=date) for i, date in enumerate(dates)],
        )))
        series.val.numRef.numCache = NumData(
            ptCount=len(values), pt=[NumVal(idx=i, v=value) for i, value in enumerate(values)],
        )
        color = COLORS[index]
        series.graphicalProperties.solidFill = color
        series.graphicalProperties.line.solidFill = color
        if index < 3:
            series.graphicalProperties.line.width = 28575
            series.marker.symbol, series.marker.size = "circle", 6
            series.marker.graphicalProperties.solidFill = color
            series.marker.graphicalProperties.line.solidFill = color
            series.smooth = False
    lines += bars
    sheet.add_chart(lines, "A8")


def solve(source=Path("/workspace/input.xlsx"), output=Path("/workspace/output")):
    with closing(load_workbook(source)) as book, closing(load_workbook(source, data_only=True)) as cached:
        graph = book.create_sheet(GRAPH)
        values = fill_summary(book["Data"], graph, cached["Data"])
        make_chart(graph, values)
        book.calculation.fullCalcOnLoad = True
        output.mkdir(parents=True, exist_ok=True)
        book.save(output / "answer.xlsx")


if __name__ == "__main__":
    solve(*(Path(arg) for arg in sys.argv[1:]))
