"""Draw five paired-column charts for consecutive groups of equipment IDs."""

from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import openpyxl


def load_data(xlsx_path: str):
    workbook = openpyxl.load_workbook(xlsx_path, data_only=True, read_only=True)
    try:
        rows = workbook.active.values
        header = next(rows)
        columns = [header.index(label) for label in ("Unique ID", "Foo", "Faa")]
        records = sorted(
            (int(row[columns[0]]), float(row[columns[1]]), float(row[columns[2]]))
            for row in rows
        )
    finally:
        workbook.close()
    if [row[0] for row in records] != list(range(1, 101)):
        raise ValueError("Expected unique IDs 1 through 100 in the input workbook")
    return records


def main():
    output_dir = Path("/workspace/output")
    output_dir.mkdir(parents=True, exist_ok=True)
    records = load_data("/workspace/input.xlsx")
    ranges = [(i, i + 19) for i in range(1, 101, 20)]
    fig, axes = plt.subplots(len(ranges), 1, figsize=(16, 20), dpi=150)

    for ax, (start_id, end_id) in zip(axes, ranges):
        subset = [r for r in records if start_id <= r[0] <= end_id]
        ids = [r[0] for r in subset]
        foo_vals = [r[1] for r in subset]
        faa_vals = [r[2] for r in subset]

        x = np.arange(len(ids))
        width = 0.38

        bars_foo = ax.bar(
            x - width / 2,
            foo_vals,
            width,
            label="Foo",
            color="#4472C4",
            edgecolor="white",
            linewidth=0.5,
        )
        bars_faa = ax.bar(
            x + width / 2,
            faa_vals,
            width,
            label="Faa",
            color="#ED7D31",
            edgecolor="white",
            linewidth=0.5,
        )

        all_vals = foo_vals + faa_vals
        max_val = max(all_vals) if all_vals else 1.0
        if all(float(v).is_integer() for v in all_vals) and max_val <= 15:
            top_tick = int(max_val) + 1
            y_top = top_tick + 0.9
            ax.set_yticks(range(top_tick + 1))
        else:
            y_top = max_val * 1.28
        ax.set_ylim(0, y_top)

        offset = 0.015 * y_top
        for bars, vals in ((bars_foo, foo_vals), (bars_faa, faa_vals)):
            for bar, val in zip(bars, vals):
                ax.text(
                    bar.get_x() + bar.get_width() / 2,
                    bar.get_height() + offset,
                    f"{val:g}",
                    ha="center",
                    va="bottom",
                    fontsize=8.5,
                    color="#222222",
                )

        ax.set_title(
            f"Unique ID {start_id}-{end_id} Analysis",
            fontsize=13,
            fontweight="bold",
            pad=8,
        )
        ax.set_xlabel("Unique ID", fontsize=10)
        ax.set_ylabel("Value", fontsize=10)
        ax.set_xticks(x)
        ax.set_xticklabels([str(i) for i in ids], fontsize=10)
        ax.set_xlim(-0.6, max(len(ids) - 0.4, 0.6))

        ax.yaxis.grid(True, linestyle="--", alpha=0.55)
        ax.set_axisbelow(True)
        ax.spines["top"].set_visible(False)
        ax.spines["right"].set_visible(False)
        ax.legend(loc="upper right", ncol=2, frameon=True, fontsize=10)

    fig.tight_layout(pad=2.0, h_pad=2.4)
    fig.savefig(output_dir / "answer.png", dpi=150, bbox_inches="tight")
    plt.close(fig)


if __name__ == "__main__":
    main()
