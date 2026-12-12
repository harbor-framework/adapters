"""Build the source-linked battery gauge and render a preview of its starting value."""
from contextlib import closing
from pathlib import Path
import sys

import matplotlib
matplotlib.use("Agg")
from matplotlib import pyplot as plt
from matplotlib.patches import Wedge
from openpyxl import load_workbook
from xlsxwriter import Workbook


CHARGED = "#2F7A33"
REMAINING = "#D9DDDA"
TITLE = "Battery Charge Level"


def make_preview(charge, destination):
    figure, axis = plt.subplots(figsize=(5.4, 4.9), dpi=140)
    figure.subplots_adjust(left=0.05, right=0.95, bottom=0.15, top=0.93)
    axis.set_aspect("equal")
    axis.axis("off")
    axis.set_xlim(-1.08, 1.08)
    axis.set_ylim(-0.57, 1.04)
    end = 180 * (1 - charge)
    for lower, upper, color in ((0, end, REMAINING), (end, 180, CHARGED)):
        axis.add_patch(Wedge((0, 0), 1, lower, upper, width=0.40, facecolor=color, edgecolor="none"))
    axis.text(0, 0.11, f"{charge:.0%}", ha="center", va="center", fontsize=35,
              fontweight="bold", color="#1A1A1A")
    figure.savefig(destination)
    plt.close(figure)


def make_workbook(sheet_name, input_rows, charge, destination):
    with Workbook(destination) as book:
        sheet = book.add_worksheet(sheet_name)
        percentage = book.add_format({"num_format": "0%"})
        for index, row in enumerate(input_rows):
            sheet.write_row(index, 0, row, percentage if index == 1 else None)
        sheet.set_column("A:B", 20)
        sheet.set_column("D:E", 21)
        sheet.write("A6", TITLE, book.add_format({"bold": True,"font_size": 15}))
        sheet.write_row("D1", ["Gauge segment", "Fraction"])
        sheet.write_column("D2", ["Charged", "Remaining", "Hidden lower semicircle", "Center label"])
        sheet.write_formula("E2", "=$B$2", percentage, charge)
        sheet.write_formula("E3", "=1-E2", percentage, 1-charge)
        sheet.write_formula("E4", "=SUM(E2:E3)", percentage, 1)
        sheet.write_formula("E5", '=TEXT($B$2,"0%")', None, f"{charge:.0%}")
        chart = book.add_chart({"type": "doughnut"})
        chart.add_series({
            "categories": [sheet_name, 1, 3, 3, 3],
            "values": [sheet_name, 1, 4, 3, 4],
            "points": [{"fill": {"color": CHARGED}, "border": {"none": True}},
                       {"fill": {"color": REMAINING}, "border": {"none": True}},
                       {"fill": {"none": True}, "border": {"none": True}}],
        })
        chart.set_rotation(270)
        chart.set_hole_size(74)
        chart.set_legend({"none": True})
        chart.set_title({"name": [sheet_name, 4, 4], "overlay": True,
                         "layout": {"x": 0.43, "y": 0.43},
                         "name_font": {"size": 29, "bold": True, "color": "#203A2C"}})
        chart.set_chartarea({"border": {"none": True}, "fill": {"color": "#FFFFFF"}})
        chart.set_size({"width": 480, "height": 282})
        sheet.insert_chart("A8", chart)


def solve(source=Path("/workspace/input.xlsx"), output=Path("/workspace/output")):
    with closing(load_workbook(source, data_only=True, read_only=True)) as workbook:
        sheet = workbook["Sheet1"]
        input_rows = list(sheet.iter_rows(min_row=1, max_row=2, min_col=1, max_col=2, values_only=True))
        charge = input_rows[1][1]
        if input_rows[1][0] != "Battery Charge" or not isinstance(charge, (int, float)) or not 0 <= charge <= 1:
            raise ValueError("The source workbook must contain a battery charge fraction in Sheet1!B2")
    output.mkdir(parents=True, exist_ok=True)
    make_workbook("Sheet1", input_rows, charge, output / "answer.xlsx")
    make_preview(charge, output / "answer.png")


if __name__ == "__main__":
    solve(*(Path(arg) for arg in sys.argv[1:]))
