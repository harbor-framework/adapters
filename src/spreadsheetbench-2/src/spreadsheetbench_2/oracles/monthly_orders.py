"""Build a native monthly orders chart with the data table in its drawing."""

import sys
import xml.etree.ElementTree as ET
from contextlib import closing
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory

import matplotlib
from openpyxl import load_workbook
from xlsxwriter import Workbook

matplotlib.use("Agg")

from matplotlib import pyplot as plt
from matplotlib.patches import Rectangle


if __package__:
    from .chart_drawing import ART, CHART, DRAWING, tag, write_chart_drawing
else:
    from chart_drawing import ART, CHART, DRAWING, tag, write_chart_drawing


COLORS = ("#245581", "#A44526", "#247050")
PREVIEW_COLORS = ("#1763A0", "#B95622", "#217457")


def cell_shape(drawing, row, column, value, column_count):
    # These bounds are measured from the chart, rather than the worksheet.
    x = 0.035 + column * (0.93 / column_count)
    y = 0.725 + row * 0.058
    anchor = ET.SubElement(drawing, tag(DRAWING, "relSizeAnchor"))
    for side, left, top in (("from", x, y), ("to", x + 0.93 / column_count, y + 0.058)):
        point = ET.SubElement(anchor, tag(DRAWING, side))
        ET.SubElement(point, tag(DRAWING, "x")).text = f"{left:.7f}"
        ET.SubElement(point, tag(DRAWING, "y")).text = f"{top:.7f}"

    shape = ET.SubElement(anchor, tag(DRAWING, "sp"))
    properties = ET.SubElement(shape, tag(DRAWING, "nvSpPr"))
    ET.SubElement(properties, tag(DRAWING, "cNvPr"), {
        "id": str(row * column_count + column + 1), "name": f"Data table R{row + 1}C{column + 1}",
    })
    ET.SubElement(properties, tag(DRAWING, "cNvSpPr"), {"txBox": "1"})

    style = ET.SubElement(shape, tag(DRAWING, "spPr"))
    geometry = ET.SubElement(style, tag(ART, "prstGeom"), {"prst": "rect"})
    ET.SubElement(geometry, tag(ART, "avLst"))
    fill = ET.SubElement(style, tag(ART, "solidFill"))
    background = "DEE8F0" if row == 0 else ("EAF1F6" if column == column_count - 1 else "FFFFFF")
    ET.SubElement(fill, tag(ART, "srgbClr"), {"val": background})
    line = ET.SubElement(style, tag(ART, "ln"), {"w": "6350"})
    ET.SubElement(ET.SubElement(line, tag(ART, "solidFill")), tag(ART, "srgbClr"), {"val": "A0AFBF"})

    body = ET.SubElement(shape, tag(DRAWING, "txBody"))
    ET.SubElement(body, tag(ART, "bodyPr"), {"anchor": "ctr", "lIns": "0", "rIns": "0", "tIns": "0", "bIns": "0"})
    ET.SubElement(body, tag(ART, "lstStyle"))
    paragraph = ET.SubElement(body, tag(ART, "p"))
    ET.SubElement(paragraph, tag(ART, "pPr"), {"algn": "ctr"})
    run = ET.SubElement(paragraph, tag(ART, "r"))
    emphasize = row == 0 or column in (0, column_count - 1)
    font = ET.SubElement(run, tag(ART, "rPr"), {"lang": "en-US", "sz": "1200", "b": str(int(emphasize))})
    ink = COLORS[row - 1][1:] if row > 0 and column == 0 else "182C40"
    ET.SubElement(ET.SubElement(font, tag(ART, "solidFill")), tag(ART, "srgbClr"), {"val": ink})
    ET.SubElement(run, tag(ART, "t")).text = str(value)


def embed_data_table(base, destination, rows):
    drawing = ET.Element(tag(CHART, "userShapes"))
    for row, values in enumerate(rows):
        for column, value in enumerate(values):
            cell_shape(drawing, row, column, value, len(values))

    write_chart_drawing(base.getvalue(), destination, drawing)


def export_preview(header, rows, destination):
    months = header[1:-1]
    figure = plt.figure(figsize=(12.45, 7.1), dpi=154, facecolor="white")
    perimeter = Rectangle((.035, .071), .936, .881, transform=figure.transFigure,
                          facecolor="#F7FAFD", edgecolor="#243D55", linewidth=2.25, zorder=-3)
    figure.add_artist(perimeter)
    figure.text(.503, .9, "Monthly Orders (January-December)", ha="center", va="center",
                color="#183653", fontsize=23, fontweight="bold")
    chart = figure.add_axes((.108, .417, .813, .365), facecolor="#F7FAFD")
    positions = range(1, 13)
    for (year, *data), color, marker in zip(rows, PREVIEW_COLORS, ("o", "s", "^"), strict=True):
        chart.plot(positions, data[:-1], label=str(year), color=color, marker=marker, lw=2.55, ms=6.2)
    chart.set(xlim=(-.5, 13.5), ylim=(15, 40), xticks=positions, xticklabels=months,
              yticks=range(15, 41, 5), ylabel="Orders")
    chart.grid(axis="y", color="#C7D4E0", linewidth=.75)
    chart.set_axisbelow(True)
    chart.tick_params(axis="both", labelsize=11, colors="#213C53")
    chart.yaxis.label.set_fontsize(13)
    for spine in chart.spines.values():
        spine.set_color("#5D778D")
        spine.set_linewidth(.9)
    chart.legend(loc="lower center", bbox_to_anchor=(.5, 1.02), ncol=3, frameon=False, fontsize=13)

    figure.text(.108, .347, "Data table", ha="left", va="center", fontsize=13,
                color="#183653", fontweight="bold")
    table = chart.table(cellText=rows, colLabels=["Year", *months, "Total"], cellLoc="center",
                        bbox=(0, -.72, 1, .47), zorder=4)
    table.auto_set_font_size(False)
    table.set_fontsize(11.5)
    for (row, column), cell in table.get_celld().items():
        cell.set_edgecolor("#71899E")
        cell.set_linewidth(.7)
        cell.set_facecolor("#D8E5F0" if row == 0 or column == 13 else "#FDFEFF")
        if row == 0:
            cell.set_text_props(weight="bold", color="#183653")
        elif column == 0:
            cell.set_text_props(weight="bold", color=PREVIEW_COLORS[row - 1])
    figure.savefig(destination)
    plt.close(figure)


def solve(source=Path("/workspace/input.xlsx"), output=Path("/workspace/output")):
    with closing(load_workbook(source, read_only=True)) as input_book:
        source_sheet = input_book.active
        sheet_name = source_sheet.title
        source_rows = list(source_sheet.iter_rows(
            min_row=2, max_row=5, min_col=2, max_col=15, values_only=True,
        ))
    table_rows = [(year, *months, sum(months)) for year, *months, _ in source_rows[1:]]
    with closing(load_workbook(source, read_only=True, data_only=True)) as input_cache:
        for row, values in enumerate(table_rows, start=3):
            if input_cache.active[f"O{row}"].value not in (None, values[-1]):
                raise ValueError(f"The cached order total in O{row} differs from the monthly sum")

    base = BytesIO()
    with Workbook(base, {"in_memory": True}) as workbook:
        sheet = workbook.add_worksheet(sheet_name)
        sheet.set_column("B:O", 11)
        header = workbook.add_format({"bold": True, "bg_color": "#DEE8F0"})
        sheet.write_row(1, 1, source_rows[0], header)
        chart = workbook.add_chart({"type": "line"})
        for index, (raw, values, color, marker) in enumerate(
            zip(source_rows[1:], table_rows, COLORS, ("circle", "square", "triangle"), strict=True), start=2,
        ):
            sheet.write_row(index, 1, raw[:-1])
            sheet.write_formula(index, 14, raw[-1], None, values[-1])
            chart.add_series({
                "name": str(raw[0]), "categories": [sheet_name, 1, 2, 1, 13],
                "values": [sheet_name, index, 2, index, 13],
                "line": {"color": color, "width": 2.25},
                "marker": {"type": marker, "size": 6, "border": {"color": color}, "fill": {"color": color}},
            })

        chart.set_title({"name": "Monthly Orders (January–December)", "name_font": {"size": 23, "bold": True}})
        chart.set_legend({"position": "top", "font": {"size": 13}})
        chart.set_x_axis({"num_font": {"size": 11}, "major_tick_mark": "none"})
        chart.set_y_axis({"name": "Orders", "min": 15, "max": 40, "major_unit": 5,
                          "num_font": {"size": 11}, "major_gridlines": {"visible": True}})
        chart.set_plotarea({"layout": {"x": 0.12, "y": 0.20, "width": 0.76, "height": 0.46}})
        chart.set_chartarea({"border": {"color": "#506B83"}, "fill": {"color": "#FFFFFF"}})
        chart.set_size({"width": 1180, "height": 650})
        sheet.insert_chart("B8", chart)

    output.mkdir(parents=True, exist_ok=True)
    # A regular chart data table only contains plotted categories. Anchor the
    # full table to the chart drawing so Total can stay visible without a series point.
    with TemporaryDirectory(prefix="orders-", dir=output) as scratch:
        workbook, preview = Path(scratch) / "answer.xlsx", Path(scratch) / "answer.png"
        embed_data_table(base, workbook, [("Year", *source_rows[0][1:]), *table_rows])
        export_preview(source_rows[0], table_rows, preview)
        workbook.replace(output / workbook.name)
        preview.replace(output / preview.name)


if __name__ == "__main__":
    solve(*(Path(arg) for arg in sys.argv[1:]))
