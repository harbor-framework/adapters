"""Add the requested Count chart and render the two source burndown charts."""

from contextlib import closing
from datetime import datetime, timedelta
from io import BytesIO
from pathlib import Path
import sys
from xml.dom import minidom
from zipfile import ZIP_DEFLATED, ZipFile

import matplotlib
matplotlib.use("Agg")
from matplotlib import pyplot as plt
from matplotlib.ticker import FuncFormatter
import numpy as np
from openpyxl import load_workbook
from openpyxl.utils.cell import column_index_from_string
from openpyxl.utils.datetime import to_excel
from xlsxwriter import Workbook


SPREADSHEET = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
PACKAGE_REL = "http://schemas.openxmlformats.org/package/2006/relationships"
TYPES = "http://schemas.openxmlformats.org/package/2006/content-types"
COUNT = "Invoice Count Burndown August 2023"
DOLLARS = "Invoice Dollars Burndown August 2023"
BLUE, GREY, ORANGE = "#205CA7", "#66717B", "#AD460D"
START = datetime(2023, 8, 1)
END = datetime(2023, 9, 10)
SHEET_PART = "xl/worksheets/sheet1.xml"
TYPES_PART = "[Content_Types].xml"


def dated_rows(sheet):
    return [(index, values) for index, values in enumerate(sheet.values, 1)
            if isinstance(values[0], datetime) and START <= values[0] <= END]


def count_chart(daily, epoch):
    buffer = BytesIO()
    with Workbook(buffer, {"in_memory": True}) as book:
        sheet = book.add_worksheet("Count")
        sheet.write_row("A3", ["Date", "Goal", "Count to be Collected"])
        dates, goals, counts = [], [], []
        for target, (source, values) in enumerate(daily, 3):
            serial = to_excel(values[0], epoch)
            goal, count = values[3], values[6]
            dates.append(serial)
            goals.append(goal)
            counts.append(count)
            for col, (address, value) in enumerate((("A", serial), ("D", goal), ("G", count))):
                sheet.write_formula(target, col, f"=Data!{address}{source}", None, value)
        chart = book.add_chart({"type": "line"})
        first, last = daily[0][0], daily[-1][0]
        assert [row for row, _ in daily] == list(range(first, last + 1))
        for column, cache, color, label in (("G", counts, GREY, "Count to be Collected"), ("D", goals, BLUE, "Goal")):
            chart.add_series({
                "name": label, "categories": f"=Data!$A${first}:$A${last}", "categories_data": dates,
                "values": f"=Data!${column}${first}:${column}${last}", "values_data": cache,
                "line": {"color": color, "width": 2.75}, "smooth": False,
            })
        chart.set_title({"name": COUNT, "name_font": {"size": 22, "bold": True}})
        chart.set_x_axis({
            "date_axis": True, "num_format": "dd/mm/yyyy", "num_font": {"rotation": -42, "size": 12},
            "min": dates[0], "max": dates[-1], "major_unit": 5, "major_unit_type": "days",
            "label_position": "low", "major_tick_mark": "outside",
        })
        chart.set_y_axis({"min": 0, "max": 800, "major_unit": 100, "num_font": {"size": 12}})
        chart.set_legend({"position": "bottom", "font": {"size": 13}})
        chart.set_size({"width": 1140, "height": 565})
        sheet.insert_chart("F4", chart)
    return buffer.getvalue()


def find(parent, namespace, name, attribute=None, value=None):
    return next((node for node in parent.getElementsByTagNameNS(namespace, name)
                 if attribute is None or node.getAttribute(attribute) == value), None)


def update_count_sheet(original, generated, date_style):
    old = minidom.parseString(original)
    new = minidom.parseString(generated)
    table = find(old, SPREADSHEET, "sheetData")
    for row in new.getElementsByTagNameNS(SPREADSHEET, "row"):
        number = row.getAttribute("r")
        existing = find(table, SPREADSHEET, "row", "r", number)
        if existing is None:
            existing = old.createElementNS(SPREADSHEET, "row")
            existing.setAttribute("r", number)
            following = next((node for node in table.getElementsByTagNameNS(SPREADSHEET, "row")
                              if int(node.getAttribute("r")) > int(number)), None)
            table.insertBefore(existing, following)
        original_cells = {node.getAttribute("r"): node for node in existing.getElementsByTagNameNS(SPREADSHEET, "c")}
        for cell in row.getElementsByTagNameNS(SPREADSHEET, "c"):
            updated = old.importNode(cell, deep=True)
            address = updated.getAttribute("r")
            previous = original_cells.get(address)
            if number == "3":
                titles = {"A3": "Date", "B3": "Goal", "C3": "Count to be Collected"}
                updated.setAttribute("t", "inlineStr")
                updated.removeChild(find(updated, SPREADSHEET, "v"))
                inline = old.createElementNS(SPREADSHEET, "is")
                text = old.createElementNS(SPREADSHEET, "t")
                text.appendChild(old.createTextNode(titles[address]))
                inline.appendChild(text)
                updated.appendChild(inline)
            if previous is not None:
                if previous.hasAttribute("s"):
                    updated.setAttribute("s", previous.getAttribute("s"))
                existing.replaceChild(updated, previous)
            else:
                existing.appendChild(updated)
            if number != "3" and address.startswith("A"):
                updated.setAttribute("s", date_style)
        cells = tuple(existing.getElementsByTagNameNS(SPREADSHEET, "c"))
        for cell in sorted(cells, key=lambda node: column_index_from_string(
            node.getAttribute("r").rstrip("0123456789"),
        )):
            existing.appendChild(cell)
    drawing = old.importNode(find(new, SPREADSHEET, "drawing"), deep=True)
    extension = find(old, SPREADSHEET, "extLst")
    old.documentElement.insertBefore(drawing, extension)
    return old.toxml(encoding="UTF-8")


def rel_target(payload, part_type, before, after):
    document = minidom.parseString(payload)
    node, = [rel for rel in document.getElementsByTagNameNS(PACKAGE_REL, "Relationship")
             if rel.getAttribute("Type").endswith("/" + part_type)]
    assert node.getAttribute("Target").endswith(before)
    node.setAttribute("Target", node.getAttribute("Target").removesuffix(before) + after)
    return document.toxml(encoding="UTF-8")


def append_chart(source, payload, destination):
    with ZipFile(source) as original, ZipFile(BytesIO(payload)) as fresh, ZipFile(
        destination, "w", compression=ZIP_DEFLATED,
    ) as result:
        date_sheet = minidom.parseString(original.read("xl/worksheets/sheet2.xml"))
        date_style = find(date_sheet, SPREADSHEET, "c", "r", "A4").getAttribute("s")
        assert date_style
        types = minidom.parseString(original.read(TYPES_PART))
        for base in ("/xl/charts/chart", "/xl/drawings/drawing"):
            template = find(types, TYPES, "Override", "PartName", base + "1.xml").cloneNode(deep=True)
            template.setAttribute("PartName", base + "2.xml")
            types.documentElement.appendChild(template)

        replacements = {
            SHEET_PART: update_count_sheet(original.read(SHEET_PART), fresh.read(SHEET_PART), date_style),
            TYPES_PART: types.toxml(encoding="UTF-8"),
        }
        additions = {
            "xl/charts/chart2.xml": fresh.read("xl/charts/chart1.xml"),
            "xl/drawings/drawing2.xml": fresh.read("xl/drawings/drawing1.xml"),
            "xl/drawings/_rels/drawing2.xml.rels": rel_target(
                fresh.read("xl/drawings/_rels/drawing1.xml.rels"), "chart", "chart1.xml", "chart2.xml",
            ),
            "xl/worksheets/_rels/sheet1.xml.rels": rel_target(
                fresh.read("xl/worksheets/_rels/sheet1.xml.rels"), "drawing", "drawing1.xml", "drawing2.xml",
            ),
        }
        assert not set(additions).intersection(original.namelist())
        for name in original.namelist():
            result.writestr(name, replacements[name] if name in replacements else original.read(name))
        for name, content in additions.items():
            result.writestr(name, content)


def style_axes(ax):
    ax.set_facecolor("white")
    ax.grid(axis="y", color="#D9D9D9", linewidth=0.85)
    ax.grid(axis="x", color="#F0F0F0", linewidth=0.5)
    ax.set_axisbelow(True)
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    ax.spines["left"].set_color("#BFBFBF")
    ax.spines["bottom"].set_color("#BFBFBF")


def preview(daily, dollars, output):
    dates_cnt = [row[0] for _, row in daily]
    dates_dlr = [row[0] for _, row in dollars]
    cnt_series = {
        "Count needed for goal": np.array([row[6] for _, row in daily], dtype=float),
        "Count goal": np.array([row[3] for _, row in daily], dtype=float),
    }
    dlr_series = {
        "Dollar Goal": np.array([row[1] for _, row in dollars], dtype=float),
        "Dollars needed for goal": np.array([row[2] for _, row in dollars], dtype=float),
    }
    grey_dlr_label = "Dollars needed for goal"
    fig, (ax1, ax2) = plt.subplots(2, 1, figsize=(16, 13), dpi=150)
    fig.patch.set_facecolor("white")

    # Chart 1: Invoice Count Burndown August 2023
    x1 = np.arange(len(dates_cnt))
    style_axes(ax1)
    ax1.plot(x1, cnt_series["Count needed for goal"], color="#7F7F7F", linewidth=2.4, label="Count to be Collected")
    ax1.plot(x1, cnt_series["Count goal"], color="#4472C4", linewidth=2.4, label="Goal")
    ax1.set_title("Invoice Count Burndown August 2023", fontsize=14, fontweight="bold", pad=12)
    ax1.set_xlim(-0.5, len(dates_cnt) - 0.5)
    ax1.set_xticks(x1)
    ax1.set_xticklabels([d.strftime("%d/%m/%Y") for d in dates_cnt], rotation=45, ha="right", rotation_mode="anchor", fontsize=8.5)
    ax1.set_ylim(0, 800)
    ax1.set_yticks(range(0, 801, 100))
    ax1.tick_params(axis="y", labelsize=10)
    ax1.legend(loc="upper right", frameon=True, facecolor="white", edgecolor="#D9D9D9", fontsize=10.5)

    # Chart 2: Invoice Dollars Burndown August 2023
    x2 = np.arange(len(dates_dlr))
    style_axes(ax2)
    ax2.plot(x2, dlr_series["Dollar Goal"] / 1000.0, color="#ED7D31", linewidth=2.4, label="Dollar Goal")
    ax2.plot(x2, dlr_series["Dollars needed for goal"] / 1000.0, color="#7F7F7F", linewidth=2.4, label=grey_dlr_label)
    ax2.set_title("Invoice Dollars Burndown August 2023", fontsize=14, fontweight="bold", pad=12)
    ax2.set_xlim(-0.5, len(dates_dlr) - 0.5)
    ax2.set_xticks(x2)
    ax2.set_xticklabels([f"{d.month}/{d.day}/{d.year}" for d in dates_dlr], rotation=45, ha="right", rotation_mode="anchor", fontsize=8.5)
    ax2.set_ylim(0, 1000)
    ax2.set_yticks(range(0, 1001, 100))
    ax2.yaxis.set_major_formatter(FuncFormatter(lambda v, _: f"${v:,.0f}"))
    ax2.set_ylabel("Thousands", fontsize=11, fontweight="bold")
    ax2.tick_params(axis="y", labelsize=10)
    ax2.legend(loc="upper right", frameon=True, facecolor="white", edgecolor="#D9D9D9", fontsize=10.5)

    plt.tight_layout(pad=2.0, h_pad=3.0)
    fig.savefig(output, dpi=150, bbox_inches="tight")
    plt.close(fig)


def solve(source=Path("/workspace/input.xlsx"), final=Path("/workspace/output")):
    with closing(load_workbook(source, read_only=True, data_only=True)) as book:
        daily = dated_rows(book["Data"])
        dollars = dated_rows(book["Dollars"])
        expected = [START + timedelta(days=i) for i in range(41)]
        assert [v[0] for _, v in daily] == expected == [v[0] for _, v in dollars]
        payload = count_chart(daily, book.epoch)
    final.mkdir(parents=True, exist_ok=True)
    append_chart(source, payload, final / "answer.xlsx")
    preview(daily, dollars, final / "answer.png")


if __name__ == "__main__":
    solve(*(Path(arg) for arg in sys.argv[1:]))
