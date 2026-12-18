"""Render the source EBITDA bridge with signed contributions and total bars."""
from contextlib import closing
from decimal import Decimal, ROUND_HALF_UP
from itertools import accumulate
from pathlib import Path
import sys

import matplotlib
matplotlib.use("Agg")
from matplotlib import pyplot as plt
from matplotlib.ticker import MultipleLocator
from openpyxl import load_workbook


TOTAL, GAIN, COST = "#214B78", "#EAC243", "#858B92"
EXPENSES = {"Employee Costs", "Direct Marketing", "Other Opex"}


def label(value):
    rounded = int(Decimal(str(abs(value))).quantize(Decimal("1"), rounding=ROUND_HALF_UP))
    return f"$({rounded})m" if value < 0 else f"${rounded}m"


def solve(source=Path("/workspace/input.xlsx"), output=Path("/workspace/output/answer.png")):
    with closing(load_workbook(source, data_only=True, read_only=True)) as book:
        cells = list(book["Sheet1"].iter_rows(min_row=3, max_row=9, min_col=1, max_col=3, values_only=True))
    categories = [name for name, _, _ in cells]
    is_total = [index in (0, len(cells) - 1) for index in range(len(cells))]
    signed = [-abs(amount) if name in EXPENSES else amount for name, _, amount in cells[:-1]]
    balances = list(accumulate(signed))
    values = [*signed, balances[-1]]
    closing_total = cells[-1][2]
    if closing_total is not None and abs(closing_total - balances[-1]) > 1e-9:
        raise ValueError("The source closing amount is inconsistent with the contributions")
    figure, plot = plt.subplots(figsize=(10.9, 5.9), dpi=154, layout="constrained")
    plot.set_title("EBITDA Waterfall ($M)", fontsize=20, pad=18, fontweight="bold")
    bar_width = 0.64
    for i, value in enumerate(values):
        start = 0 if is_total[i] else balances[i-1]
        end = value if is_total[i] else balances[i]
        bottom = min(start, end)
        top = max(start, end)
        color = TOTAL if is_total[i] else GAIN if value > 0 else COST
        plot.bar(i, top-bottom, bottom=bottom, width=bar_width, color=color, zorder=3)
        plot.annotate(label(value), (i, top), xytext=(0, 6), textcoords="offset points",
                      ha="center", va="bottom", fontsize=11, color="#253A50", fontweight="bold")
        if i < len(balances):
            plot.hlines(end, i+bar_width/2, i+1-bar_width/2,
                        color="#667482", linestyle="dashed", lw=0.9, zorder=1)
    plot.set_xticks(range(len(categories)), categories, fontsize=10)
    plot.set_ylim(0, max(balances) * 1.13)
    plot.set_ylabel("$M")
    plot.yaxis.set_major_locator(MultipleLocator(5))
    plot.set_axisbelow(True)
    plot.grid(axis="y", color="#DBE3EB", linewidth=0.7)
    plot.spines[["top", "right"]].set_visible(False)
    output.parent.mkdir(parents=True, exist_ok=True)
    figure.savefig(output)
    plt.close(figure)


if __name__ == "__main__":
    solve(*(Path(arg) for arg in sys.argv[1:]))
