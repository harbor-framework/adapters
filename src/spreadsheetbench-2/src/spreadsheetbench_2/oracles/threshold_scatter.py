"""Create a three-series scatter workbook and a chart preview from the input dates and values."""

import datetime
import os
import matplotlib

matplotlib.use("Agg")
import matplotlib.dates as mdates
import matplotlib.pyplot as plt
import openpyxl
from openpyxl.chart import Reference, ScatterChart, Series
from openpyxl.chart.axis import ChartLines
from openpyxl.chart.label import DataLabelList
from openpyxl.chart.marker import Marker
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side


def solve():
    input_path = "/workspace/input.xlsx"
    output_dir = "/workspace/output"
    os.makedirs(output_dir, exist_ok=True)

    wb = openpyxl.load_workbook(input_path)
    ws = wb.active

    rows = []
    for r in range(2, ws.max_row + 1):
        raw_d, raw_v = ws.cell(r, 1).value, ws.cell(r, 2).value
        if raw_d is None or raw_v is None:
            continue
        if isinstance(raw_d, datetime.datetime):
            dt = raw_d.date()
        elif isinstance(raw_d, datetime.date):
            dt = raw_d
        else:
            dt = datetime.date.fromisoformat(str(raw_d)[:10])
        rows.append((r, dt, float(raw_v)))

    last_row = rows[-1][0]
    headers = {3: "Low (<7)", 4: "Normal (7-12)", 5: "High (>12)", 6: "Min", 7: "Max"}
    for col_idx, title in headers.items():
        ws.cell(1, col_idx, title)

    hdr_font = Font(bold=True, color="1F2937")
    hdr_fill = PatternFill(fill_type="solid", start_color="E5E7EB", end_color="E5E7EB")
    thin = Side(style="thin", color="D1D5DB")
    border = Border(left=thin, right=thin, top=thin, bottom=thin)

    for col_idx in range(1, 8):
        c = ws.cell(1, col_idx)
        c.font, c.fill, c.border = hdr_font, hdr_fill, border
        c.alignment = Alignment(horizontal="center", vertical="center")

    for r, _, _ in rows:
        ws.cell(r, 1).number_format = "mmm-yy"
        ws.cell(r, 2).number_format = "General"
        ws.cell(r, 3, f"=IF(B{r}<7,B{r},NA())").number_format = "General"
        ws.cell(r, 4, f"=IF(AND(B{r}>=7,B{r}<=12),B{r},NA())").number_format = "General"
        ws.cell(r, 5, f"=IF(B{r}>12,B{r},NA())").number_format = "General"
        ws.cell(r, 6, 7).number_format = "General"
        ws.cell(r, 7, 12).number_format = "General"
        for col_idx in range(1, 8):
            ws.cell(r, col_idx).border = border
            ws.cell(r, col_idx).alignment = Alignment(horizontal="center")

    for col_let, w in [
        ("A", 12),
        ("B", 10),
        ("C", 13),
        ("D", 16),
        ("E", 13),
        ("F", 9),
        ("G", 9),
    ]:
        ws.column_dimensions[col_let].width = w
    wb.calculation.fullCalcOnLoad = True

    max_y = max(16, int(max(v for _, _, v in rows)) + 2)
    chart = ScatterChart()
    chart.scatterStyle = "lineMarker"
    chart.varyColors = False
    chart.title = "Monthly Blood Sugar Levels"
    chart.x_axis.title = "Date"
    chart.y_axis.title = "Blood Sugar Level"
    chart.x_axis.delete = False
    chart.y_axis.delete = False
    chart.x_axis.tickLblPos = "low"
    chart.y_axis.tickLblPos = "nextTo"
    chart.x_axis.majorGridlines = ChartLines()
    chart.y_axis.majorGridlines = ChartLines()
    chart.x_axis.number_format = "mmm-yy"
    chart.x_axis.scaling.min = (rows[0][1] - datetime.date(1899, 12, 30)).days - 28
    chart.x_axis.scaling.max = (rows[-1][1] - datetime.date(1899, 12, 30)).days + 25
    chart.x_axis.majorUnit = 30
    chart.y_axis.scaling.min = 0
    chart.y_axis.scaling.max = max_y
    chart.y_axis.majorUnit = 1
    chart.legend.position = "r"
    chart.width, chart.height = 24, 13.5

    xvals = Reference(ws, min_col=1, min_row=2, max_row=last_row)
    for col_idx, hex_color in [(3, "0070C0"), (4, "00A651"), (5, "E02020")]:
        yvals = Reference(ws, min_col=col_idx, min_row=1, max_row=last_row)
        s = Series(yvals, xvals, title_from_data=True)
        s.graphicalProperties.line.noFill = True
        s.smooth = False
        s.marker = Marker(symbol="circle", size=8)
        s.marker.graphicalProperties.solidFill = hex_color
        s.marker.graphicalProperties.line.solidFill = hex_color
        s.dLbls = DataLabelList()
        s.dLbls.showVal = True
        s.dLbls.showCatName = False
        s.dLbls.showSerName = False
        s.dLbls.showPercent = False
        s.dLbls.showLegendKey = False
        s.dLbls.dLblPos = "r"
        chart.series.append(s)

    for col_idx in (6, 7):
        yvals = Reference(ws, min_col=col_idx, min_row=1, max_row=last_row)
        s = Series(yvals, xvals, title_from_data=True)
        s.marker = Marker(symbol="none")
        s.smooth = False
        s.graphicalProperties.line.solidFill = "FF7F00"
        s.graphicalProperties.line.prstDash = "dash"
        s.graphicalProperties.line.width = 25400
        chart.series.append(s)

    ws.add_chart(chart, f"A{last_row + 2}")
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.page_setup.orientation = ws.ORIENTATION_LANDSCAPE
    ws.page_setup.paperSize = ws.PAPERSIZE_A4
    ws.page_setup.fitToWidth = 1
    ws.page_setup.fitToHeight = 1
    wb.save(os.path.join(output_dir, "answer.xlsx"))

    fig, ax = plt.subplots(figsize=(11, 6.5), dpi=200)
    dates = [dt for _, dt, _ in rows]
    vals = [v for _, _, v in rows]
    x_nums = [mdates.date2num(dt) for dt in dates]

    def scatter_cat(cond, color, label):
        pts = [(x, v) for x, v in zip(x_nums, vals) if cond(v)]
        return ax.scatter(
            [p[0] for p in pts],
            [p[1] for p in pts],
            color=color,
            s=90,
            zorder=4,
            label=label,
        )

    h_low = scatter_cat(lambda v: v < 7, "#0070C0", "Low (<7)")
    h_norm = scatter_cat(lambda v: 7 <= v <= 12, "#00A651", "Normal (7-12)")
    h_high = scatter_cat(lambda v: v > 12, "#E02020", "High (>12)")
    h_min = ax.axhline(
        7, color="#FF7F00", linestyle="--", linewidth=2.0, zorder=3, label="Min"
    )
    h_max = ax.axhline(
        12, color="#FF7F00", linestyle="--", linewidth=2.0, zorder=3, label="Max"
    )

    for x, v in zip(x_nums, vals):
        lbl = str(int(v)) if float(v).is_integer() else f"{v:g}"
        dy = 4 if (7.0 <= v <= 7.4 or 12.0 <= v <= 12.4) else 0
        ax.annotate(
            lbl,
            (x, v),
            xytext=(8, dy),
            textcoords="offset points",
            ha="left",
            va="center",
            fontsize=10,
            fontweight="bold",
            color="#111827",
            bbox=dict(
                boxstyle="round,pad=0.15",
                facecolor="white",
                edgecolor="none",
                alpha=0.8,
            ),
            zorder=5,
        )

    ax.set_xticks(x_nums)
    ax.set_xticklabels([dt.strftime("%b-%y") for dt in dates], fontsize=10)
    ax.set_xlim(x_nums[0] - 15, x_nums[-1] + 22)
    ax.set_ylim(0, max_y)
    ax.set_yticks(range(0, max_y + 1, 1))
    ax.grid(True, color="#E5E7EB", linewidth=0.8, zorder=1)
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    ax.set_title("Monthly Blood Sugar Levels", fontsize=15, fontweight="bold", pad=14)
    ax.set_xlabel("Date", fontsize=11, labelpad=8)
    ax.set_ylabel("Blood Sugar Level", fontsize=11, labelpad=8)
    ax.legend(
        handles=[h_low, h_norm, h_high, h_min, h_max],
        loc="center left",
        bbox_to_anchor=(1.02, 0.5),
        frameon=True,
        edgecolor="#D1D5DB",
        fontsize=10,
        handlelength=2.8,
    )
    fig.tight_layout()
    fig.savefig(os.path.join(output_dir, "answer.png"), dpi=200, bbox_inches="tight")
    plt.close(fig)


if __name__ == "__main__":
    solve()
