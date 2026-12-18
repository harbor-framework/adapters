"""Draw four source-based forecast charts with on-point data labels."""

from contextlib import closing
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path
import sys

import matplotlib
matplotlib.use("Agg")
from matplotlib import pyplot as plt
from matplotlib.font_manager import FontProperties
from matplotlib.transforms import Bbox
from openpyxl import load_workbook


STYLES = {
    "Street": ("#21568C", "o"),
    "Mgmt-Base": ("#9C4D11", "s"),
    "Mgmt-Low": ("#AD2539", "^"),
    "Mgmt-High": ("#207348", "D"),
}
CASES = tuple(STYLES)
CANDIDATE_OFFSETS = (
    (0, 18), (0, -18), (33, 16), (-33, 16), (33, -16), (-33, -16), (52, 0), (-52, 0),
    (0, 31), (0, -31), (54, 25), (-54, 25), (54, -25), (-54, -25), (0, 44), (0, -44),
    (66, 30), (-66, 30), (66, -30), (-66, -30),
)


def currency(value):
    rounded = int(Decimal(str(round(value, 8))).quantize(Decimal("1"), rounding=ROUND_HALF_UP))
    return f"$({abs(rounded):,})m" if rounded < 0 else f"${rounded:,}m"


def percent(value, axis=False):
    magnitude = f"{abs(value):.1f}"
    if value >= 0:
        return f"{magnitude}%"
    return f"({magnitude})%" if axis else f"({magnitude}%)"


def read_block(sheet, header):
    row = next(index for index, values in enumerate(sheet.values, 1) if values[0] == header)
    fields = list(sheet.iter_rows(min_row=row + 1, max_row=row + 5, max_col=6, values_only=True))
    years = tuple(name for name in fields[0] if isinstance(name, str) and name.endswith("E"))
    indices = [fields[0].index(year) for year in years]
    series = {line[0]: [float(line[col]) for col in indices] for line in fields[1:]}
    return years, series


def assign_labels(axis, data, formatter, title):
    figure = axis.figure
    renderer = figure.canvas.get_renderer()
    one_point = figure.dpi / 72
    font = FontProperties(size=12, weight="bold")
    points = [tuple(axis.transData.transform((i, val))) for values in data.values() for i, val in enumerate(values)]
    markers = [Bbox.from_bounds(x - 6, y - 6, 12, 12) for x, y in points]
    placed = []
    panel = axis.get_window_extent(renderer)
    y_top = panel.y1 + (58 * one_point if title == "EBIT" else 4 * one_point)
    region = Bbox.from_extents(panel.x0 - 20, panel.y0 + 3, panel.x1 + 20, y_top)
    titles = axis.title.get_window_extent(renderer)
    placed.append(titles.expanded(1.06, 1.10))

    order = ("Mgmt-Low", "Mgmt-High", "Mgmt-Base", "Street")
    for year in range(len(next(iter(data.values())))):
        for case in order:
            value = data[case][year]
            text = formatter(value)
            px, py = axis.transData.transform((year, value))
            candidates = CANDIDATE_OFFSETS
            if title == "EBIT" and year == 1:
                # These scenario lines run close together at FY27E. Name each one in its callout.
                text = f"{case}\n{text}"
                candidates = ((0, 31), (0, -32), (67, 25), (-67, 25), (67, -28), (-67, -28),
                              (0, 50), (0, -50), (76, 48), (-76, 48), *CANDIDATE_OFFSETS)
            metrics = [renderer.get_text_width_height_descent(line, font, ismath=False)
                       for line in text.splitlines()]
            w = max(width for width, _, _ in metrics)
            h = 1.28 * sum(height for _, height, _ in metrics)
            accepted = None
            for dx, dy in candidates:
                x, y = px + dx * one_point, py + dy * one_point
                label = Bbox.from_bounds(x - w / 2 - 5, y - h / 2 - 5, w + 10, h + 10)
                inside = region.contains(label.x0, label.y0) and region.contains(label.x1, label.y1)
                if inside and not any(label.overlaps(other) for other in (*markers, *placed)):
                    accepted = dx, dy, label
                    break
            if accepted is None:
                raise ValueError(f"No position for {title} {case} point {year}")
            dx, dy, label = accepted
            placed.append(label)
            color = STYLES[case][0]
            axis.annotate(
                text, (year, value), xytext=(dx, dy), textcoords="offset points",
                ha="center", va="center", color=color, fontproperties=font, parse_math=False,
                bbox={"boxstyle": "round,pad=.17", "facecolor": "white", "edgecolor": "none"},
                arrowprops={"arrowstyle": "-", "color": color, "lw": 1.2, "shrinkA": 0, "shrinkB": 4},
                annotation_clip=False, zorder=6,
            )


def solve(source=Path("/workspace/input.xlsx"), destination=Path("/workspace/output/answer.png")):
    with closing(load_workbook(source, data_only=True, read_only=True)) as book:
        sheet = book["Sheet1"]
        specs = (
            ("Revenue", "Revenue", (400, 1600), range(400, 1601, 200), currency, 1),
            ("EBIT", "EBIT", (-60, 90), (-60, -10, 40, 90), currency, 1),
            ("Revenue Growth Y-o-Y (%)", "Revenue Growth (%)", (0, 35), range(0, 36, 5), percent, 100),
            ("EBIT margin (%)", "EBIT margin (%)", (-10, 10), range(-10, 11, 5), percent, 100),
        )
        cases = [(read_block(sheet, heading), name, limits, tuple(ticks), formatter, factor)
                 for heading, name, limits, ticks, formatter, factor in specs]

    fig, axes = plt.subplots(2, 2, figsize=(19, 12.6), dpi=144, facecolor="white")
    fig.subplots_adjust(left=.074, right=.969, top=.865, bottom=.106, wspace=.17, hspace=.49)
    for axis, ((years, values), title, limits, ticks, formatter, factor) in zip(axes.flat, cases, strict=True):
        data = {case: [v * factor for v in values[case]] for case in CASES}
        for case, (color, marker) in STYLES.items():
            axis.plot(range(len(years)), data[case], label=case, color=color, marker=marker,
                      markersize=7, linewidth=2.3, clip_on=False, zorder=3)
        axis.set_title(title, size=18, weight="bold", pad=53 if title == "EBIT" else 15)
        axis.set(xlim=(-.43, len(years) - .57), ylim=limits)
        axis.set_xticks(range(len(years)), years, fontsize=12)
        axis.set_yticks(ticks, [formatter(x, axis=True) if formatter is percent else formatter(x) for x in ticks],
                        fontsize=11)
        axis.spines[["top", "right"]].set_visible(False)
        axis.spines[["left", "bottom"]].set_color("#5D6A78")
        axis.set_axisbelow(True)
        axis.grid(axis="y", color="#D9E1E9", linewidth=.8)
        axis.legend(loc="upper center", bbox_to_anchor=(.5, -.12), ncol=4, frameon=False, fontsize=11)

    fig.canvas.draw()
    for axis, ((years, values), title, _limits, _ticks, formatter, factor) in zip(axes.flat, cases, strict=True):
        data = {case: [v * factor for v in values[case]] for case in CASES}
        assign_labels(axis, data, formatter, title)
    destination.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(destination)
    plt.close(fig)


if __name__ == "__main__":
    solve(*(Path(arg) for arg in sys.argv[1:]))
