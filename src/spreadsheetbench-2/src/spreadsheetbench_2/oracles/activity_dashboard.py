"""Create the editable monthly activity dashboard and its printable preview."""

from calendar import month_name
from datetime import date
from io import BytesIO
from pathlib import Path
from xml.etree import ElementTree
from zipfile import ZipFile

import matplotlib
import matplotlib.pyplot as plt
import numpy as np
from matplotlib.patches import Patch
from openpyxl import load_workbook
from openpyxl.chart import BarChart, LineChart, PieChart, Reference
from openpyxl.chart.data_source import (
    AxDataSource,
    NumData,
    NumVal,
    StrData,
    StrRef,
    StrVal,
)
from openpyxl.chart.label import DataLabelList
from openpyxl.chart.series import DataPoint
from openpyxl.styles import Font, PatternFill
from openpyxl.utils import get_column_letter

matplotlib.use("Agg")
MONTHS = list(month_name)[1:]
CATEGORIES = ["Desk drops", "Newsletters", "SharePoint Changes"]
COLORS = ["#2857A4", "#B95214", "#386D34"]


def link_series(series, label_range, labels, values):
    label_cache = StrData(
        ptCount=len(labels),
        pt=[StrVal(idx=i, v=value) for i, value in enumerate(labels)],
    )
    series.cat = AxDataSource(strRef=StrRef(f=str(label_range), strCache=label_cache))
    series.val.numRef.numCache = NumData(
        formatCode="General",
        ptCount=len(values),
        pt=[NumVal(idx=i, v=int(value)) for i, value in enumerate(values)],
    )


def add_charts(sheet, counts):
    line = LineChart()
    line.title = "Monthly Activity Trends"
    line.y_axis.majorUnit = 1
    bars = BarChart()
    bars.type = "col"
    bars.title = "Share of Activity Per Month"
    bars.grouping = "percentStacked"
    bars.overlap = 100
    bars.y_axis.numFmt = "0%"
    bars.y_axis.scaling.max = 1
    bars.y_axis.majorUnit = 0.25
    data = Reference(sheet, min_col=2, max_col=4, min_row=1, max_row=13)
    labels = Reference(sheet, min_col=1, min_row=2, max_row=13)
    for chart in (line, bars):
        chart.add_data(data, titles_from_data=True)
        chart.legend.position = "b"
        chart.width, chart.height = 30, 13
        chart.y_axis.scaling.min = 0
        for index, (series, color) in enumerate(zip(chart.series, COLORS)):
            link_series(series, labels, MONTHS, counts[index])
            series.graphicalProperties.line.solidFill = color[1:]
            series.graphicalProperties.solidFill = color[1:]
            if chart is line:
                series.marker.symbol = "circle"
                series.marker.size = 6
                series.marker.graphicalProperties.solidFill = color[1:]
                series.marker.graphicalProperties.line.solidFill = color[1:]
    pie = PieChart()
    pie.title = "Split for The Year"
    pie.width, pie.height = 15, 13
    pie.legend.position = "b"
    pie.add_data(Reference(sheet, min_col=2, max_col=4, min_row=14), from_rows=True)
    (series,) = pie.series
    link_series(
        series,
        Reference(sheet, min_col=2, max_col=4, min_row=1),
        CATEGORIES,
        counts.sum(axis=1),
    )
    for index, color in enumerate(COLORS):
        point = DataPoint(idx=index)
        point.graphicalProperties.solidFill = color[1:]
        series.dPt.append(point)
    pie.dLbls = DataLabelList(showPercent=True)
    sheet.add_chart(line, "F3")
    sheet.add_chart(pie, "W3")
    sheet.add_chart(bars, "F31")


def save_with_cached_counts(book, sheet, cached, destination):
    archive = BytesIO()
    book.save(archive)
    part = f"xl/worksheets/sheet{book.index(sheet) + 1}.xml"
    with ZipFile(archive) as generated, ZipFile(destination, "w") as output:
        for item in generated.infolist():
            data = generated.read(item)
            if item.filename == part:
                root = ElementTree.fromstring(data)
                for cell in root.findall(".//{*}c"):
                    address = cell.get("r")
                    if address in cached:
                        cell.find("{*}v").text = str(cached[address])
                data = ElementTree.tostring(root)
            output.writestr(item, data)


def build_workbook(source, destination):
    book = load_workbook(source)
    tracker, sheet = book["Sharepoint Tracker"], book["Data"]
    counts = np.zeros((len(CATEGORIES), 12), dtype=int)
    earliest_year = None
    for when, *flags in tracker.iter_rows(min_row=2, max_col=4, values_only=True):
        if not isinstance(when, date):
            continue
        if earliest_year is None:
            earliest_year = when.year
        if when.year != earliest_year:
            raise ValueError("The dashboard input must contain one calendar year")
        for index, flag in enumerate(flags):
            counts[index, when.month - 1] += flag is True
    if earliest_year is None:
        raise ValueError("No dated entries in Sharepoint Tracker")
    for index, label in enumerate(["Months", *CATEGORIES], 1):
        cell = sheet.cell(1, index, label)
        cell.font = Font(color="FFFFFF", bold=True)
        cell.fill = PatternFill("solid", fgColor="294B6D")
        sheet.column_dimensions[cell.column_letter].width = 22
    cached = {}
    row_limit = max(1000, tracker.max_row)
    dates = f"'Sharepoint Tracker'!$A$2:$A${row_limit}"
    for month, label in enumerate(MONTHS, 1):
        sheet.cell(month + 1, 1, label)
        for index in range(len(CATEGORIES)):
            letter = get_column_letter(index + 2)
            flags = f"'Sharepoint Tracker'!${letter}$2:${letter}${row_limit}"
            formula = (
                f'=COUNTIFS({dates},">="&DATE({earliest_year},{month},1),'
                f'{dates},"<"&DATE({earliest_year},{month + 1},1),{flags},TRUE)'
            )
            cell = sheet.cell(month + 1, index + 2, formula)
            cached[cell.coordinate] = int(counts[index, month - 1])
    sheet["A14"] = "Total"
    for index, total in enumerate(counts.sum(axis=1), 2):
        letter = get_column_letter(index)
        cell = sheet.cell(14, index, f"=SUM({letter}2:{letter}13)")
        cached[cell.coordinate] = int(total)
    for cell in sheet[14][:4]:
        cell.font = Font(bold=True, color="294B6D")
    add_charts(sheet, counts)
    save_with_cached_counts(book, sheet, cached, destination)
    return counts


def render_dashboard(counts, destination):
    months = MONTHS
    categories = CATEGORIES
    colors = COLORS
    x = np.arange(12)
    fig = plt.figure(figsize=(16, 11), dpi=150, facecolor="white")
    fig.suptitle("Overview Dashboard", fontsize=16, fontweight="bold", y=0.97)
    gs = fig.add_gridspec(
        2,
        2,
        width_ratios=[1.75, 1.05],
        height_ratios=[1.0, 1.05],
        left=0.06,
        right=0.97,
        top=0.90,
        bottom=0.09,
        hspace=0.52,
        wspace=0.18,
    )

    ax1 = fig.add_subplot(gs[0, 0])
    for idx, (cat, color, ms) in enumerate(zip(categories, colors, [7.5, 6.5, 5.5])):
        ax1.plot(
            x,
            counts[idx],
            label=cat,
            color=color,
            linewidth=2.3,
            marker="o",
            markersize=ms,
        )
    max_count = max(int(counts.max()), 1)
    ax1.set_title("Monthly Activity Trends", fontsize=13, fontweight="bold", pad=12)
    ax1.set_xlim(-0.4, 11.4)
    ax1.set_xticks(x)
    ax1.set_xticklabels(months, rotation=25, ha="right", fontsize=9.5)
    ax1.set_yticks(range(max_count + 1))
    ax1.set_ylim(-0.12, max_count + 0.35)
    ax1.set_ylabel("Count", fontsize=10)
    ax1.grid(axis="y", linestyle="--", alpha=0.45)
    ax1.set_axisbelow(True)
    ax1.spines["top"].set_visible(False)
    ax1.spines["right"].set_visible(False)
    ax1.legend(
        loc="upper center",
        bbox_to_anchor=(0.5, -0.23),
        ncol=3,
        frameon=True,
        fontsize=9.5,
    )

    ax2 = fig.add_subplot(gs[0, 1])
    yearly_totals = counts.sum(axis=1)
    wedges, _, autotexts = ax2.pie(
        yearly_totals,
        colors=colors,
        startangle=90,
        counterclock=False,
        autopct="%1.0f%%",
        pctdistance=0.62,
        wedgeprops={"edgecolor": "white", "linewidth": 1.8},
    )
    for txt in autotexts:
        txt.set_color("white")
        txt.set_fontsize(11)
        txt.set_fontweight("bold")
    ax2.set_title("Split for The Year", fontsize=13, fontweight="bold", pad=12)
    ax2.legend(
        wedges,
        categories,
        loc="upper center",
        bbox_to_anchor=(0.5, -0.06),
        ncol=3,
        frameon=True,
        fontsize=9,
        columnspacing=0.9,
        handletextpad=0.4,
    )

    ax3 = fig.add_subplot(gs[1, :])
    month_totals = counts.sum(axis=0)
    pcts = np.where(month_totals > 0, counts / np.maximum(month_totals, 1) * 100.0, 0.0)
    bottoms = np.zeros(12)
    for idx, (cat, color) in enumerate(zip(categories, colors)):
        pct = pcts[idx]
        pos = [m for m in range(12) if pct[m] > 0]
        if pos:
            ax3.bar(
                pos,
                pct[pos],
                bottom=bottoms[pos],
                width=0.65,
                color=color,
                edgecolor="#1f2937",
                linewidth=0.7,
            )
            for m in pos:
                if pct[m] >= 10:
                    ax3.text(
                        m,
                        bottoms[m] + pct[m] / 2.0,
                        f"{pct[m]:.0f}%",
                        ha="center",
                        va="center",
                        color="white",
                        fontsize=12.0,
                        fontweight="bold",
                    )
        bottoms += pct

    legend_handles = [
        Patch(facecolor=c, label=cat) for cat, c in zip(categories, colors)
    ]
    ax3.set_title("Share of Activity Per Month", fontsize=13, fontweight="bold", pad=12)
    ax3.set_xlim(-0.6, 11.6)
    ax3.set_xticks(x)
    ax3.set_xticklabels(months, fontsize=10)
    ticks = range(0, 101, 25)
    ax3.set_yticks(ticks, [f"{v}%" for v in ticks], fontsize=11)
    ax3.set_ylim(0, 102)
    ax3.set_ylabel("Percentage of Activity", fontsize=10)
    ax3.grid(axis="y", linestyle=":", color="#657486", linewidth=1.1)
    ax3.set_axisbelow(True)
    ax3.spines["top"].set_visible(False)
    ax3.spines["right"].set_visible(False)
    ax3.legend(
        handles=legend_handles,
        loc="upper center",
        bbox_to_anchor=(0.5, -0.15),
        ncol=3,
        frameon=True,
        fontsize=9.5,
    )

    fig.savefig(destination, dpi=150, bbox_inches="tight", pad_inches=0.25)
    plt.close(fig)


if __name__ == "__main__":
    output = Path("/workspace/output")
    output.mkdir(parents=True, exist_ok=True)
    counts = build_workbook(Path("/workspace/input.xlsx"), output / "answer.xlsx")
    render_dashboard(counts, output / "answer.png")
