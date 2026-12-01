"""Build the three-level expense sunburst from the workbook's source rows."""

from collections import defaultdict
from contextlib import closing
from math import cos, isfinite, radians, sin
from pathlib import Path

import matplotlib

matplotlib.use("Agg")

from matplotlib import pyplot as plt
from openpyxl import load_workbook


COLORS = {
    "HR": ("#15558C", "#236BAA", "#3073AE"),
    "IT": ("#D55F22", "#E47731", "#F38C41"),
    "Sales": ("#969696", "#AAAAAA", "#BEBEBE"),
}


def expense_totals(source):
    totals = [defaultdict(float) for _ in range(3)]
    with closing(load_workbook(source, data_only=True, read_only=True)) as book:
        rows = book.active.iter_rows(min_row=3, min_col=2, max_col=5, values_only=True)
        if next(rows) != ("Department", "Category", "Subcategory", "Spend"):
            raise ValueError("The table must contain Department, Category, Subcategory and Spend")
        for department, category, subcategory, spend in rows:
            if (department, category, subcategory, spend) == (None, None, None, None):
                continue
            if (department not in COLORS or not category or not subcategory
                    or type(spend) not in (int, float) or not isfinite(spend) or spend <= 0):
                raise ValueError(f"Invalid expense row for {department!r}, {category!r}, {subcategory!r}")
            labels = department, category, subcategory
            for level, prefixes in enumerate(totals, start=1):
                prefixes[labels[:level]] += spend
    if not totals[0]:
        raise ValueError("The expense table is empty")
    return totals


def draw_ring(axis, amounts, level):
    radius = (0.48, 0.74, 1.0)[level]
    width = (0.28, 0.26, 0.26)[level]
    # Ordering every level by its full path keeps children within their parent sector.
    paths = sorted(amounts)
    wedges, _ = axis.pie(
        [amounts[path] for path in paths], radius=radius,
        colors=[COLORS[path[0]][level] for path in paths],
        startangle=60, counterclock=False,
        wedgeprops={"width": width, "linewidth": 1.5, "edgecolor": "white"},
    )
    for wedge, path in zip(wedges, paths, strict=True):
        angle = radians((wedge.theta1 + wedge.theta2) / 2)
        midpoint = radius - width / 2
        axis.text(
            midpoint * cos(angle), midpoint * sin(angle), path[-1],
            ha="center", va="center", fontsize=16 if level == 0 else 12,
            fontweight="semibold", color="white" if path[0] == "HR" else "#171717",
        )


def solve(source=Path("/workspace/input.xlsx"), destination=Path("/workspace/output/answer.png")):
    figure, axis = plt.subplots(figsize=(8.8, 8.8), dpi=155, layout="constrained")
    for level, amounts in enumerate(expense_totals(source)):
        draw_ring(axis, amounts, level)
    axis.set_title("Expense Breakdown", fontsize=24, fontweight="bold", pad=8)
    axis.set(xlim=(-1.06, 1.06), ylim=(-1.06, 1.06))
    axis.set_axis_off()
    destination.parent.mkdir(parents=True, exist_ok=True)
    figure.savefig(destination)
    plt.close(figure)


if __name__ == "__main__":
    solve()
