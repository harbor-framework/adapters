"""Draw the portfolio bubble chart from the public revenue, growth and market size data."""

from pathlib import Path

import matplotlib

matplotlib.use("Agg")

import matplotlib.pyplot as plt
import numpy as np
from matplotlib.ticker import MultipleLocator, PercentFormatter, StrMethodFormatter
from openpyxl import load_workbook


def portfolio(sheet):
    rows = list(
        sheet.iter_rows(min_row=5, max_row=13, min_col=13, max_col=16, values_only=True)
    )
    _, revenue, growth, size = zip(*rows)
    colors = [
        "#23814f" if s == max(size) else "#ce3838" if s == min(size) else "#497bb0"
        for s in size
    ]
    fig, ax = plt.subplots(figsize=(12, 6.5), layout="constrained")
    ax.set_title("Product Portfolio Analysis", fontsize=20, fontweight="bold", pad=18)
    ax.set(
        xlabel="Revenue", ylabel="Growth rate", xlim=(10000, 140000), ylim=(0, 0.185)
    )
    ax.xaxis.set_major_locator(MultipleLocator(10000))
    ax.xaxis.set_major_formatter(StrMethodFormatter("{x:,.0f}"))
    ax.yaxis.set_major_locator(MultipleLocator(0.025))
    ax.yaxis.set_major_formatter(PercentFormatter(1, decimals=1))
    ax.grid(color="#dce1e5")
    ax.set_axisbelow(True)
    ax.scatter(
        revenue,
        growth,
        s=np.asarray(size) * 0.9,
        c=colors,
        edgecolors="white",
        linewidths=1.4,
    )
    for label, x, y, area in rows:
        ax.annotate(
            label,
            (x, y),
            xytext=(np.sqrt(area * 0.9) / 2 + 2, 0),
            textcoords="offset points",
            va="center",
            fontweight="bold",
            fontsize=12,
        )
    return fig


if __name__ == "__main__":
    workbook = load_workbook("/workspace/input.xlsx", read_only=True, data_only=True)
    try:
        figure = portfolio(workbook.active)
        output = Path("/workspace/output")
        output.mkdir(parents=True, exist_ok=True)
        figure.savefig(output / "answer.png", dpi=160, facecolor="white")
        plt.close(figure)
    finally:
        workbook.close()
