"""Build an editable football field chart from the six source valuation ranges."""

import sys
from pathlib import Path

from openpyxl import load_workbook
from xlsxwriter import Workbook


TITLE = "Project Mars - Standalone Valuation Summary"
DARK = "#1B3F73"
LIGHT = "#85C1E9"
INK = "#18283B"


def solve(source=Path("/workspace/input.xlsx"), output=Path("/workspace/output")):
    with source.open("rb") as stream:
        workbook = load_workbook(stream, data_only=True, read_only=True)
        source_rows = list(workbook.active.iter_rows(min_row=3, max_row=8, min_col=2, max_col=4, values_only=True))
        workbook.close()

    output.mkdir(exist_ok=True, parents=True)
    with Workbook(output / "answer.xlsx") as workbook:
        sheet = workbook.add_worksheet("Valuation")
        header = workbook.add_format({"bold": True, "font_color": "#FFFFFF", "bg_color": DARK})
        price = workbook.add_format({"num_format": "$0.00"})
        wrapped = workbook.add_format({"text_wrap": True, "valign": "vcenter"})
        sheet.write_row("A1", ["Methodology", "Low Value (USD)", "High Value (USD)", "Range width (USD)"], header)
        sheet.set_column("A:A", 53)
        sheet.set_column("B:D", 17)
        for row, (label, low, high) in enumerate(source_rows, start=2):
            label = "\n".join(" ".join(part.split()) for part in label.splitlines())
            sheet.write(f"A{row}", label, wrapped)
            sheet.write_number(f"B{row}", low, price)
            sheet.write_number(f"C{row}", high, price)
            sheet.write_formula(f"D{row}", f"=C{row}-B{row}", price, round(high - low, 2))
            sheet.set_row(row - 1, 32)

        chart = workbook.add_chart({"type": "bar", "subtype": "stacked"})
        categories = "=Valuation!$A$2:$A$7"
        chart.add_series({
            "name": "Low value", "categories": categories, "values": "=Valuation!$B$2:$B$7",
            "fill": {"none": True}, "border": {"none": True}, "gap": 70,
            "data_labels": {"value": True, "position": "inside_end", "num_format": "$0.00",
                            "font": {"color": INK, "size": 12, "bold": True}},
        })
        chart.add_series({
            "name": "Valuation range", "categories": categories, "values": "=Valuation!$D$2:$D$7",
            "fill": {"color": DARK}, "border": {"none": True},
            "points": [{"fill": {"color": DARK if i < 4 else LIGHT}} for i in range(6)],
            # The Calc chart exporter displays the range width when a custom
            # label references a cell. Store the input's actual high as text.
            "data_labels": {"value": False, "position": "inside_end", "font": {"size": 12, "bold": True},
                            "custom": [{"value": f"${high:.2f}",
                                        "font": {"size": 12, "bold": True, "color": "#FFFFFF" if i < 4 else INK}}
                                       for i, (_, _, high) in enumerate(source_rows)]},
        })
        chart.set_title({"name": TITLE, "name_font": {"size": 21, "bold": True, "color": INK}})
        chart.set_legend({"none": True})
        chart.set_x_axis({"min": 15, "max": 65, "major_unit": 5, "num_format": "$0.00",
                          "name": "Share Price (USD)", "label_position": "next_to",
                          "num_font": {"size": 12, "color": INK},
                          "major_gridlines": {"visible": True, "line": {"color": "#D6DFE9"}}})
        chart.set_y_axis({"reverse": True, "crossing": "max", "num_font": {"size": 13, "color": INK},
                          "major_tick_mark": "none", "label_position": "low"})
        chart.set_size({"width": 1420, "height": 640})
        chart.set_plotarea({"layout": {"x": 0.38, "y": 0.12, "width": 0.58, "height": 0.69},
                            "border": {"none": True}})
        chart.set_chartarea({"border": {"none": True}, "fill": {"color": "#FFFFFF"}})
        sheet.insert_chart("A11", chart)


if __name__ == "__main__":
    solve(*(Path(arg) for arg in sys.argv[1:]))
