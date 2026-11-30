"""Enter the released receipt and summarize sales by customer and category."""

import sys
from collections import defaultdict
from io import BytesIO
from math import fsum
from pathlib import Path
from zipfile import ZipFile

from lxml import etree
from openpyxl import load_workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter, quote_sheetname


RECEIPT_CUSTOMER = "连塘合作养殖社"
# The released receipt lists 1,600 kg of 育成期配合饲料 under 保育/育肥料.
RECEIPT_TONNES = 1600 / 1000
SHEET_NS = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
CATEGORIES = ("开口料", "保育/育肥料", "蛋禽料", "水禽料", "沉水鱼料", "浮水鱼料")


def customer_rows(sheet):
    customers = defaultdict(list)
    for row in range(1, sheet.max_row + 1):
        for name_col in (2, 11):
            first = get_column_letter(name_col + 2)
            last = get_column_letter(name_col + 7)
            name = sheet.cell(row, name_col).value
            quantity = sheet.cell(row, name_col + 1).value
            if name and quantity == f"=SUM({first}{row}:{last}{row})":
                customers[name].append(tuple(sheet.cell(row, col) for col in range(name_col + 2, name_col + 8)))
    return customers


def write_with_caches(workbook, output, sheet_caches):
    # Preserve the live input links while making the initial values available
    # to readers that inspect the workbook before an Excel recalculation.
    buffer = BytesIO()
    workbook.save(buffer)
    with ZipFile(buffer) as original, ZipFile(output, "w") as updated:
        for item in original.infolist():
            content = original.read(item)
            cached = sheet_caches.get(item.filename)
            if cached:
                root = etree.fromstring(content)
                for node in root.iter(SHEET_NS + "c"):
                    address = node.get("r")
                    if address in cached:
                        node.find(SHEET_NS + "v").text = str(cached[address])
                content = etree.tostring(root)
            updated.writestr(item, content)


def solve(in_dir=Path("/workspace/input"), out_dir=Path("/workspace/output")):
    input_file = in_dir / "2026年区域渠道销量统计表.xlsx"
    workbook = load_workbook(input_file)
    source = workbook["12月"]
    customers = customer_rows(source)
    (receipt_categories,) = customers[RECEIPT_CUSTOMER]
    feed = receipt_categories[1]
    feed.value = round((feed.value or 0) + RECEIPT_TONNES, 2)
    # In the released template L41 is the customer's total, L54/N54
    # summarize its channel group, and L57 is the workbook total.
    original_values = load_workbook(input_file, data_only=True)[source.title]
    updated_totals = {"L41", "L54", "N54", "L57"}
    source_cache = {}
    for row in source:
        for cell in row:
            if cell.data_type == "f":
                original = original_values[cell.coordinate].value
                if original is not None:
                    source_cache[cell.coordinate] = (
                        round(original + RECEIPT_TONNES, 2)
                        if cell.coordinate in updated_totals else original
                    )

    summary = workbook.create_sheet("汇总统计")
    summary.append(["2026年12月份客户销量分类汇总表"])
    summary.merge_cells("A1:H1")
    summary.append(["客户名称", "数量(吨)", *CATEGORIES])
    source_name = quote_sheetname(source.title)
    cached = {}
    for row, (customer, records) in enumerate(customers.items(), start=3):
        summary.cell(row, 1, customer)
        quantity = summary.cell(row, 2, f"=SUM(C{row}:H{row})")
        category_totals = []
        for col, source_cells in enumerate(zip(*records), start=3):
            formula = "=" + "+".join(f"{source_name}!{cell.coordinate}" for cell in source_cells)
            target = summary.cell(row, col, formula)
            amount = round(fsum(cell.value or 0 for cell in source_cells), 2)
            cached[target.coordinate] = amount
            category_totals.append(amount)
        cached[quantity.coordinate] = round(fsum(category_totals), 2)

    last = summary.max_row
    summary.append(["合计", *(f"=SUM({col}3:{col}{last})" for col in "BCDEFGH")])
    for col in "BCDEFGH":
        cached[f"{col}{last + 1}"] = round(fsum(cached[f"{col}{row}"] for row in range(3, last + 1)), 2)
    for row in summary.iter_rows(min_row=3, min_col=2, max_col=8):
        for cell in row:
            cell.number_format = "0.00;-0.00;"
    for row in (1, 2, summary.max_row):
        for cell in summary[row]:
            cell.font = Font(bold=True, color="FFFFFF" if row < 3 else "17365D")
            cell.fill = PatternFill("solid", fgColor="17365D" if row < 3 else "E7EFF8")
            cell.alignment = Alignment(horizontal="center", vertical="center")
    summary.column_dimensions["A"].width = 25
    for col in "BCDEFGH":
        summary.column_dimensions[col].width = 17
    summary.row_dimensions[1].height = 24
    summary.freeze_panes = "B3"

    out_dir.mkdir(parents=True, exist_ok=True)
    write_with_caches(workbook, out_dir / input_file.name, {
        "xl/worksheets/sheet1.xml": source_cache,
        "xl/worksheets/sheet2.xml": cached,
    })


if __name__ == "__main__":
    solve(*(Path(arg) for arg in sys.argv[1:]))
