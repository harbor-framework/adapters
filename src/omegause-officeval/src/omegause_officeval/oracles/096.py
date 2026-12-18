"""Create the editable height-entry form and its linked scatter chart."""

import sys
from io import BytesIO
from pathlib import Path
from zipfile import ZipFile

import xlsxwriter
from lxml import etree


def solve(output):
    output.mkdir(parents=True, exist_ok=True)
    buffer = BytesIO()
    with xlsxwriter.Workbook(buffer) as book:
        sheet = book.add_worksheet("身高统计")
        header = book.add_format(
            {
                "bold": True,
                "align": "center",
                "valign": "vcenter",
                "font_size": 16,
                "font_color": "#244660",
            }
        )
        style = {
            "align": "center",
            "valign": "vcenter",
            "border": 1,
            "border_color": "#728699",
        }
        label = book.add_format({**style, "bold": True, "bg_color": "#D9E5EF"})
        entry = book.add_format({**style, "bg_color": "#FFF2CC"})
        sheet.set_column("A:A", 13)
        sheet.set_column("B:K", 8)
        sheet.set_row(0, 32)
        sheet.set_row(1, 23)
        sheet.set_row(2, 23)
        sheet.merge_range("A1:K1", "11～20岁身高统计表", header)
        sheet.write("A2", "年龄", label)
        sheet.write("A3", "身高/cm", label)
        sheet.write_row("B2", list(range(11, 21)), label)
        for col in range(1, 11):
            sheet.write_blank(2, col, None, entry)
        chart = book.add_chart({"type": "scatter"})
        chart.add_series(
            {
                "name": "身高",
                "categories": ["身高统计", 1, 1, 1, 10],
                "values": ["身高统计", 2, 1, 2, 10],
                "values_data": [None] * 10,
                "line": {"none": True},
                "marker": {"type": "circle", "size": 7, "fill": {"color": "#286184"}},
                "data_labels": {"value": True, "position": "above"},
            }
        )
        chart.set_title({"name": "11～20岁身高统计图"})
        chart.set_x_axis({"name": "年龄", "min": 11, "max": 20, "major_unit": 1})
        chart.set_y_axis(
            {
                "name": "身高/cm",
                "min": 0,
                "max": 200,
                "major_unit": 50,
                "major_gridlines": {"visible": True},
            }
        )
        chart.set_legend({"none": True})
        chart.show_blanks_as("gap")
        chart.set_size({"width": 680, "height": 365})
        sheet.insert_chart("A5", chart)

    # XlsxWriter omits the default gap setting. Make it explicit so a fresh
    # form opens consistently with no height points until the user enters one.
    c = "{http://schemas.openxmlformats.org/drawingml/2006/chart}"
    with (
        ZipFile(buffer) as source,
        ZipFile(output / "11～20岁身高统计表.xlsx", "w") as target,
    ):
        for member in source.infolist():
            data = source.read(member)
            if member.filename == "xl/charts/chart1.xml":
                root = etree.fromstring(data)
                chart_xml = root.find(c + "chart")
                if chart_xml.find(c + "dispBlanksAs") is None:
                    gap = etree.Element(c + "dispBlanksAs", val="gap")
                    chart_xml.find(c + "plotVisOnly").addnext(gap)
                data = etree.tostring(
                    root, encoding="UTF-8", xml_declaration=True, standalone=True
                )
            target.writestr(member, data)


if __name__ == "__main__":
    solve(Path(sys.argv[2]) if len(sys.argv) == 3 else Path("/workspace/output"))
