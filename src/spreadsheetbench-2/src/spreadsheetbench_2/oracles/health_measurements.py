"""Show February and March measurements with gaps on unrecorded days."""

from datetime import date, datetime, timedelta
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import openpyxl
from matplotlib.lines import Line2D


def main():
    start_dt, end_dt = date(2024, 2, 8), date(2024, 3, 8)
    records = {}
    workbook = openpyxl.load_workbook(
        "/workspace/input.xlsx", data_only=True, read_only=True
    )
    try:
        for name in ("Feb24", "Mar24"):
            for stamp, day, time, *values in workbook[name].iter_rows(
                min_row=3, max_col=7, values_only=True
            ):
                if isinstance(stamp, datetime) and start_dt <= stamp.date() <= end_dt:
                    records[stamp.date()] = (
                        day,
                        time.strftime("%H:%M") if time else "",
                        *(
                            np.nan if value is None else float(value)
                            for value in values
                        ),
                    )
    finally:
        workbook.close()
    dates = [start_dt + timedelta(days=i) for i in range((end_dt - start_dt).days + 1)]
    days = [records.get(d, (d.strftime("%a"), ""))[0] for d in dates]
    times = [records.get(d, ("", ""))[1] for d in dates]
    series_config = [
        ("Systolic", 2, "#1D4ED8"),
        ("Diastolic", 3, "#EA580C"),
        ("Pulse", 4, "#15803D"),
        ("Sugar", 5, "#7E22CE"),
    ]

    n = len(dates)
    x = np.arange(n)
    fig, ax = plt.subplots(figsize=(22, 8.5), dpi=150)
    fig.subplots_adjust(left=0.055, right=0.985, top=0.86, bottom=0.23)

    for label, idx, color in series_config:
        y = np.array(
            [
                records.get(d, (None, None, np.nan, np.nan, np.nan, np.nan))[idx]
                for d in dates
            ],
            dtype=float,
        )
        ax.plot(x, y, label=label, color=color, linewidth=2.2, marker="o", markersize=5)

    ax.set_xlim(-0.5, n - 0.5)
    ax.set_ylim(0, 250)
    ax.set_yticks(np.arange(0, 251, 50))
    ax.set_yticks(np.arange(0, 251, 25), minor=True)
    ax.set_xticks([])
    ax.set_ylabel("Measurement Value", fontsize=11, labelpad=10)
    ax.yaxis.grid(True, which="major", color="#D1D5DB", linewidth=0.8)
    ax.yaxis.grid(True, which="minor", color="#F3F4F6", linewidth=0.6, linestyle="--")
    for i in range(n):
        ax.axvline(i, color="#F3F4F6", linewidth=0.6, zorder=0)
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)

    trans = ax.get_xaxis_transform()
    h = 0.068
    for lvl in range(1, 5):
        ax.add_artist(
            Line2D(
                [-0.5, n - 0.5],
                [-lvl * h, -lvl * h],
                transform=trans,
                color="#9CA3AF" if lvl == 4 else "#D1D5DB",
                linewidth=0.8,
                clip_on=False,
            )
        )
    for i in range(n + 1):
        ax.add_artist(
            Line2D(
                [i - 0.5, i - 0.5],
                [0.0, -3 * h],
                transform=trans,
                color="#CBD5E1",
                linewidth=0.8,
                clip_on=False,
            )
        )
    for i, d in enumerate(dates):
        ax.text(
            i,
            -0.5 * h,
            times[i],
            transform=trans,
            ha="center",
            va="center",
            fontsize=8.5,
            color="#374151",
            clip_on=False,
        )
        ax.text(
            i,
            -1.5 * h,
            days[i],
            transform=trans,
            ha="center",
            va="center",
            fontsize=8.5,
            color="#1F2937",
            clip_on=False,
        )
        ax.text(
            i,
            -2.5 * h,
            f"{d.strftime('%b')} {d.day}",
            transform=trans,
            ha="center",
            va="center",
            fontsize=8.5,
            color="#111827",
            clip_on=False,
        )
    for lvl_idx, name in enumerate(("Time", "Day", "Date", "Month")):
        ax.text(
            -0.68,
            -(lvl_idx + 0.5) * h,
            name,
            transform=trans,
            ha="right",
            va="center",
            fontsize=8.5,
            fontweight="bold",
            color="#4B5563",
            clip_on=False,
        )

    g0 = 0
    while g0 < n:
        g1 = g0
        while g1 + 1 < n and (dates[g1 + 1].year, dates[g1 + 1].month) == (
            dates[g0].year,
            dates[g0].month,
        ):
            g1 += 1
        for edge in (g0 - 0.5, g1 + 0.5):
            ax.add_artist(
                Line2D(
                    [edge, edge],
                    [0.0, -4 * h],
                    transform=trans,
                    color="#9CA3AF",
                    linewidth=1.1,
                    clip_on=False,
                )
            )
        ax.text(
            0.5 * (g0 + g1),
            -3.5 * h,
            dates[g0].strftime("%B %Y"),
            transform=trans,
            ha="center",
            va="center",
            fontsize=9.5,
            fontweight="bold",
            color="#111827",
            clip_on=False,
        )
        g0 = g1 + 1

    ax.legend(
        loc="lower center",
        bbox_to_anchor=(0.5, 1.015),
        ncol=4,
        frameon=True,
        fontsize=10.5,
    )
    fig.suptitle(
        "Health Measurements Over Time (Feb 8 – Mar 8, 2024)",
        y=0.965,
        fontsize=15,
        fontweight="bold",
    )

    Path("/workspace/output").mkdir(parents=True, exist_ok=True)
    fig.savefig("/workspace/output/answer.png", dpi=150, facecolor="white")
    plt.close(fig)


if __name__ == "__main__":
    main()
