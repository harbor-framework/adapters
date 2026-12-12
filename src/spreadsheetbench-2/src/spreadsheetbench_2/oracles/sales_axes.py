"""Build a two-axis line chart with worksheet-linked Month tick labels."""

from contextlib import closing
from io import BytesIO
from pathlib import Path
import sys
import xml.etree.ElementTree as ET

from openpyxl import load_workbook
from xlsxwriter import Workbook


if __package__:
    from .chart_drawing import ART, CHART, DRAWING, tag, write_chart_drawing
else:
    from chart_drawing import ART, CHART, DRAWING, tag, write_chart_drawing


HORIZONTAL_START = 0.12
HORIZONTAL_WIDTH = 0.82


def label(drawing, number, midpoint, month, sheet):
    anchor = ET.SubElement(drawing, tag(DRAWING, "relSizeAnchor"))
    for kind, x, y in (("from", midpoint - .041, .17), ("to", midpoint + .041, .204)):
        corner = ET.SubElement(anchor, tag(DRAWING, kind))
        ET.SubElement(corner, tag(DRAWING, "x")).text = f"{x:.8f}"
        ET.SubElement(corner, tag(DRAWING, "y")).text = f"{y:.8f}"
    shape = ET.SubElement(anchor, tag(DRAWING, "sp"), {"textlink": f"{sheet}!$C${number + 1}"})
    metadata = ET.SubElement(shape, tag(DRAWING, "nvSpPr"))
    ET.SubElement(metadata, tag(DRAWING, "cNvPr"), {"id": str(number), "name": f"Month tick {number}"})
    ET.SubElement(metadata, tag(DRAWING, "cNvSpPr"), {"txBox": "1"})
    props = ET.SubElement(shape, tag(DRAWING, "spPr"))
    geometry = ET.SubElement(props, tag(ART, "prstGeom"), {"prst": "rect"})
    ET.SubElement(geometry, tag(ART, "avLst"))
    ET.SubElement(props, tag(ART, "noFill"))
    ET.SubElement(ET.SubElement(props, tag(ART, "ln")), tag(ART, "noFill"))
    text = ET.SubElement(shape, tag(DRAWING, "txBody"))
    ET.SubElement(text, tag(ART, "bodyPr"), {"anchor": "ctr", "lIns": "0", "rIns": "0", "tIns": "0", "bIns": "0"})
    ET.SubElement(text, tag(ART, "lstStyle"))
    paragraph = ET.SubElement(text, tag(ART, "p"))
    ET.SubElement(paragraph, tag(ART, "pPr"), {"algn": "ctr"})
    run = ET.SubElement(paragraph, tag(ART, "r"))
    style = ET.SubElement(run, tag(ART, "rPr"), {"lang": "en-US", "sz": "1300", "b": "1"})
    ET.SubElement(ET.SubElement(style, tag(ART, "solidFill")), tag(ART, "srgbClr"), {"val": "203B54"})
    ET.SubElement(style, tag(ART, "latin"), {"typeface": "Calibri"})
    ET.SubElement(run, tag(ART, "t")).text = month


def configure_chart_labels(chart):
    # Keep the rendering explicit for each importer. Omitted flags
    # render differently when Calc imports an attached drawing.
    for labels in chart.iter(tag(CHART, "dLbls")):
        value = labels.find(tag(CHART, "showVal"))
        index = list(labels).index(value)
        labels.insert(index, ET.Element(tag(CHART, "showLegendKey"), {"val": "0"}))
        for flag in ("showCatName", "showSerName", "showPercent", "showBubbleSize"):
            ET.SubElement(labels, tag(CHART, flag), {"val": "0"})
    for trend in chart.iter(tag(CHART, "trendline")):
        ET.SubElement(trend, tag(CHART, "dispRSqr"), {"val": "0"})
        ET.SubElement(trend, tag(CHART, "dispEq"), {"val": "0"})
    for line_chart in chart.iter(tag(CHART, "lineChart")):
        axes = line_chart.find(tag(CHART, "axId"))
        line_chart.insert(list(line_chart).index(axes), ET.Element(tag(CHART, "smooth"), {"val": "0"}))
        for series in line_chart.findall(tag(CHART, "ser")):
            ET.SubElement(series, tag(CHART, "smooth"), {"val": "0"})


def attach_month_labels(content, output, months, sheet_name):
    drawing = ET.Element(tag(CHART, "userShapes"))
    for number, month in enumerate(months, start=1):
        midpoint = HORIZONTAL_START + HORIZONTAL_WIDTH * (number - .5) / len(months)
        label(drawing, number, midpoint, month, sheet_name)
    write_chart_drawing(content, output, drawing, prepare_chart=configure_chart_labels)


def solve(source=Path("/workspace/input.xlsx"), output=Path("/workspace/output")):
    with closing(load_workbook(source, read_only=True, data_only=True)) as input_book:
        sheet_name = input_book.active.title
        header, *rows = input_book.active.iter_rows(min_row=1, max_row=9, max_col=4, values_only=True)
    base = BytesIO()
    with Workbook(base, {"in_memory": True}) as workbook:
        sheet = workbook.add_worksheet(sheet_name)
        sheet.set_column("A:D", 13)
        titles = workbook.add_format({"bold": True, "bg_color": "#E8EEF5"})
        sheet.write_row("A1", header, titles)
        for index, values in enumerate(rows, start=1):
            sheet.write_row(index, 0, values)
        chart = workbook.add_chart({"type": "line"})
        for x, y, color, position in ((0, 1, "#225E98", "above"), (2, 3, "#A14325", "below")):
            secondary = x > 0
            chart.add_series({
                "name": [sheet_name, 0, y], "categories": [sheet_name, 1, x, len(rows), x],
                "values": [sheet_name, 1, y, len(rows), y],
                "x2_axis": secondary, "y2_axis": secondary, "smooth": False,
                "line": {"color": color, "width": 2.5},
                "marker": {"type": "circle", "size": 6, "border": {"color": color}, "fill": {"color": color}},
                "trendline": {"type": "linear", "name": f"Linear ({header[y]})",
                              "line": {"color": color, "width": 2, "dash_type": "dash"}},
                "data_labels": {"value": True, "position": position, "num_format": "#,##0",
                                "font": {"color": color, "size": 12}},
            })
        horizontal = {"major_tick_mark": "outside", "position_axis": "between", "num_font": {"size": 12},
                      "name_font": {"size": 15, "bold": True, "color": "#203B54"},
                      "line": {"color": "#203B54", "width": 1.3}}
        chart.set_x_axis({**horizontal, "name": header[0], "position": "bottom", "label_position": "low"})
        chart.set_x2_axis({**horizontal, "name": header[2], "position": "top", "visible": True,
                           "label_position": "none"})
        vertical = {"min": 5000, "max": 30000, "major_unit": 5000, "num_format": "#,##0",
                    "num_font": {"size": 12}, "major_tick_mark": "outside"}
        chart.set_y_axis({**vertical, "name": "Sales", "major_gridlines": {
            "visible": True, "line": {"color": "#DCE5EE"},
        }})
        chart.set_y2_axis({**vertical, "visible": False, "crossing": "max",
                           "major_gridlines": {"visible": False}})
        chart.set_legend({"position": "bottom", "font": {"size": 13}})
        chart.set_plotarea({
            "layout": {"x": HORIZONTAL_START, "y": .22, "width": HORIZONTAL_WIDTH, "height": .555},
            "fill": {"color": "#F7FAFD"}, "border": {"color": "#203B54", "width": 1.3},
        })
        chart.set_chartarea({"fill": {"color": "#FFFFFF"}, "border": {"none": True}})
        chart.set_size({"width": 1080, "height": 600})
        sheet.insert_chart("F2", chart)
    output.mkdir(parents=True, exist_ok=True)
    attach_month_labels(base.getvalue(), output / "answer.xlsx", [row[2] for row in rows], sheet_name)


if __name__ == "__main__":
    solve(*(Path(arg) for arg in sys.argv[1:]))
