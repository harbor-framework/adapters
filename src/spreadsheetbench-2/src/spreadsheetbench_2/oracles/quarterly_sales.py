"""Build an editable stacked chart and an export of the quarterly sales."""

import sys
from pathlib import Path

import matplotlib

matplotlib.use("Agg")

import matplotlib.pyplot as plt
from matplotlib.ticker import MultipleLocator
from openpyxl import load_workbook
from xlsxwriter import Workbook
from xlsxwriter.utility import xl_col_to_name


DARK = "#20476E"
AMBER = "#F1A523"
INK = "#15293D"


def stacked_quarters(rows):
    quarters = rows[0][2:]
    years = (rows[1][0], rows[3][0])
    type_a = rows[1][2:] + rows[3][2:]
    type_b = rows[2][2:] + rows[4][2:]
    positions = [0, 1, 2, 3, 5, 6, 7, 8]

    fig, ax = plt.subplots(figsize=(11.8, 7.1), layout="constrained")
    ax.set_title("Sales Analysis", fontweight="bold", fontsize=20, pad=53)
    ax.set(ylabel="Sales Value", ylim=(0, max(a + b for a, b in zip(type_a, type_b)) + 2))
    ax.yaxis.set_major_locator(MultipleLocator(1))
    ax.set_xticks(positions, quarters * len(years))
    ax.set_xlabel("Quarter by Year", labelpad=33)
    ax.grid(axis="y", color="#e0e7ee")
    ax.set_axisbelow(True)
    ax.spines[["top", "right"]].set_visible(False)
    ax.axvline(4, color="#b4beca", linewidth=1, linestyle=":")
    lower = ax.bar(positions, type_a, 0.74, color="#164A77", edgecolor="#0c365d", linewidth=0.6, label="Type A")
    upper = ax.bar(positions, type_b, 0.74, bottom=type_a, color="#F6AA22", edgecolor="#9e6211", linewidth=0.6, label="TypeB")
    ax.bar_label(lower, labels=[str(v) if v else "" for v in type_a], label_type="center",
                 color="white", fontsize=12, fontweight="bold")
    ax.bar_label(upper, label_type="center", color="#211806", fontsize=12, fontweight="bold")
    for x, value in zip(positions, type_a):
        if value == 0:
            ax.annotate("0", (x, 0), xytext=(-34, 3), textcoords="offset points", color="#24456b")
    for x, year in zip((1.5, 6.5), years):
        ax.text(x, -0.10, str(year), transform=ax.get_xaxis_transform(), ha="center", fontweight="bold")
    ax.legend(loc="lower center", bbox_to_anchor=(0.5, 1.025), ncols=2, frameon=True,
              framealpha=1, edgecolor="#CFD9E2", fontsize=15, columnspacing=2.8, borderpad=0.6)
    return fig


def solve(source=Path("/workspace/input.xlsx"), output=Path("/workspace/output")):
    input_book = load_workbook(source, read_only=True, data_only=True)
    source_rows = list(input_book.active.iter_rows(max_row=5, max_col=6, values_only=True))
    input_book.close()
    quarters = source_rows[0][2:]
    output.mkdir(parents=True, exist_ok=True)

    with Workbook(output / "answer.xlsx") as workbook:
        sheet = workbook.add_worksheet("Sales")
        sheet.set_column("A:D", 15)
        header = workbook.add_format({"bold": True, "bg_color": DARK, "font_color": "#FFFFFF"})
        for row, values in enumerate(source_rows):
            sheet.write_row(row, 0, values, header if row == 0 else None)
        sheet.write_row("A8", ["Year", "Quarter", "Type A", "TypeB"], header)

        a_values = []
        for group, source_start in enumerate((2, 4)):
            if group:
                a_values.append(None)
            year, _, *a_sales = source_rows[source_start - 1]
            _, _, *b_sales = source_rows[source_start]
            for i, (quarter, value_a, value_b) in enumerate(zip(quarters, a_sales, b_sales)):
                row = 9 + group * (len(quarters) + 1) + i
                col = xl_col_to_name(i + 2)
                if i == 0:
                    sheet.write_formula(f"A{row}", f"=$A${source_start}", None, str(year))
                sheet.write_formula(f"B{row}", f"=${col}$1", None, quarter)
                sheet.write_formula(f"C{row}", f"=${col}${source_start}", None, value_a)
                sheet.write_formula(f"D{row}", f"=${col}${source_start + 1}", None, value_b)
                a_values.append(value_a)

        chart = workbook.add_chart({"type": "column", "subtype": "stacked"})
        labels = {"value": True, "position": "center", "num_format": "0"}
        chart.add_series({
            "name": "=Sales!$C$8", "categories": "=Sales!$A$9:$B$17", "values": "=Sales!$C$9:$C$17",
            "fill": {"color": DARK}, "border": {"none": True}, "gap": 65,
            "data_labels": {**labels, "font": {"size": 14, "bold": True, "color": "#FFFFFF"},
                            "custom": [{"font": {"color": INK, "size": 12, "bold": True}} if x == 0 else None
                                       for x in a_values]},
        })
        chart.add_series({
            "name": "=Sales!$D$8", "categories": "=Sales!$A$9:$B$17", "values": "=Sales!$D$9:$D$17",
            "fill": {"color": AMBER}, "border": {"none": True},
            "data_labels": {**labels, "font": {"size": 14, "bold": True, "color": INK}},
        })
        chart.set_title({"name": "Sales Analysis", "name_font": {"size": 24, "bold": True, "color": INK}})
        chart.set_legend({"position": "top", "font": {"size": 15, "color": INK}})
        chart.set_x_axis({"name": "Quarters", "num_font": {"size": 13, "color": INK},
                          "name_font": {"size": 14, "color": INK}, "major_tick_mark": "none"})
        chart.set_y_axis({"name": "Sales Value", "min": 0, "max": 14, "major_unit": 1,
                          "num_font": {"size": 12, "color": INK}, "name_font": {"size": 14, "color": INK},
                          "major_gridlines": {"visible": True, "line": {"color": "#DFE7EE"}}})
        chart.set_chartarea({"border": {"none": True}, "fill": {"color": "#FFFFFF"}})
        chart.set_size({"width": 1180, "height": 720})
        sheet.insert_chart("G2", chart)

    figure = stacked_quarters(source_rows)
    figure.savefig(output / "answer.png", dpi=160, facecolor="white")
    plt.close(figure)


if __name__ == "__main__":
    solve(*(Path(arg) for arg in sys.argv[1:]))
