"""Replace the cost-schedule image with two editable tables and format the printable quote."""

import copy
import datetime
import math
import os
import posixpath
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile
from lxml import etree
from openpyxl import load_workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import column_index_from_string, get_column_letter
from openpyxl.utils.datetime import to_excel
from openpyxl.worksheet.pagebreak import Break

HEADERS = ["序号", "项目名称", "项目特征描述", "工程量", "单位", "综合单价（元）", "合价（元）", "施工/供应说明", "使用部位", "备注"]
TABLES = [
    (69, "五、环控与照明物资清单", [
        ("环流风机", "低噪声轴流，防潮电机", 36, "台", 1850, "温室内部"),
        ("湿帘纸芯", "150mm厚高效蒸发湿帘", 220, "㎡", 165, "湿帘墙"),
        ("LED补光灯", "植物生长光谱，防水等级IP65", 168, "盏", 680, "育苗区"),
        ("遮阳幕布", "外白内黑节能幕，阻燃处理", 8600, "㎡", 22, "顶部遮阳"),
        ("电动卷膜器", "24V直流，带限位保护", 44, "套", 960, "侧窗通风"),
    ]),
    (79, "六、物联网设备预算清单", [
        ("温湿度传感器", "温度、湿度双测点，防水外壳", 28, "支", 520, "栽培区"),
        ("CO₂传感器", "NDIR原理，量程0-5000ppm", 12, "支", 1680, "生产区"),
        ("土壤/基质水分传感器", "电容式，带温度补偿", 24, "支", 780, "种植槽"),
        ("LoRa采集网关", "工业级，支持断点续传", 6, "台", 3900, "控制间"),
        ("生产大屏看板", "55英寸显示屏，含支架与信号盒", 2, "套", 6800, "运营中心"),
    ]),
]


def has_ref(formula, col_i, row_i):
    for m in re.finditer(r"\$?([A-Z]{1,3})\$?(\d+)(?:\s*:\s*\$?([A-Z]{1,3})\$?(\d+))?", formula.upper()):
        c1, r1 = column_index_from_string(m.group(1)), int(m.group(2))
        c2, r2 = (column_index_from_string(m.group(3)), int(m.group(4))) if m.group(3) else (c1, r1)
        if min(c1, c2) <= col_i <= max(c1, c2) and min(r1, r2) <= row_i <= max(r1, r2):
            return True
    return False


def solve(in_arg="/workspace/input", out_arg="/workspace/output"):
    if os.path.isdir(in_arg):
        cands = sorted(f for f in os.listdir(in_arg) if f.endswith((".xlsx", ".xlsm")) and not f.startswith("~$"))
        in_path = os.path.join(in_arg, next((f for f in cands if "报价表" in f), cands[0]))
    else:
        in_path = in_arg
    if out_arg.lower().endswith((".xlsx", ".xlsm")):
        os.makedirs(os.path.dirname(os.path.abspath(out_arg)), exist_ok=True)
        out_path = out_arg
    else:
        os.makedirs(out_arg, exist_ok=True)
        out_path = os.path.join(out_arg, os.path.basename(in_path))

    wb = load_workbook(in_path)
    ws = wb["智慧农业报价表"] if "智慧农业报价表" in wb.sheetnames else wb.active
    ws._images = [img for img in ws._images if img.anchor._from.row != 68]
    def_w = float(ws.sheet_format.defaultColWidth or 8.43)
    def_h = float(ws.sheet_format.defaultRowHeight or 15.0)
    col_w = lambda c: float(ws.column_dimensions[get_column_letter(c)].width or def_w) if get_column_letter(c) in ws.column_dimensions else def_w
    row_h = lambda r: float(ws.row_dimensions[r].height or def_h) if r in ws.row_dimensions else def_h

    for mr in [m for m in list(ws.merged_cells.ranges) if m.min_row <= 88 and m.max_row >= 69]:
        ws.unmerge_cells(str(mr))
    for r in (77, 78):
        ws.row_dimensions[r].height = row_h(67)
        for c in range(1, 11):
            cl = ws.cell(r, c, None)
            cl.fill, cl.border, cl.number_format = PatternFill(fill_type=None), Border(), "General"
            cl.font = Font(name="微软雅黑", size=ws.cell(67, c).font.sz or 10)

    b_src = ws.cell(61, 1).border
    b_col = copy.copy(b_src.top.color) if (b_src and b_src.top and b_src.top.color) else None
    thin = Side(style="thin", color=b_col) if b_col else Side(style="thin")
    grid = Border(left=thin, right=thin, top=thin, bottom=thin)
    body_sz = ws.cell(61, 1).font.sz or 10

    for r0, title, items in TABLES:
        for c in range(1, 11):
            tc = ws.cell(r0, c, title if c == 1 else None)
            tc.font = Font(name="微软雅黑", size=11, bold=True, color="FF1F4E3D")
            tc.fill = PatternFill(fill_type="solid", fgColor="FFDDEFE7")
            tc.alignment, tc.border = Alignment(horizontal="center", vertical="center"), copy.copy(grid)

            hc = ws.cell(r0 + 1, c, HEADERS[c - 1])
            hc.font = Font(name="微软雅黑", size=10, bold=True, color="FFFFFFFF")
            hc.fill = PatternFill(fill_type="solid", fgColor="FF2F7D62")
            hc.alignment, hc.border = copy.copy(ws.cell(60, c).alignment), copy.copy(grid)

            sc = ws.cell(r0 + 7, c, f"{title} 小计" if c == 1 else (f"=SUM(G{r0+2}:G{r0+6})" if c == 7 else None))
            sf = copy.copy(ws.cell(66, c).font)
            sf.name, sf.bold, sf.sz = "微软雅黑", True, ws.cell(66, 1).font.sz or 10
            sc.font, sc.fill = sf, PatternFill(fill_type="solid", fgColor="FFFFF2CC")
            sc.alignment, sc.number_format = copy.copy(ws.cell(66, c).alignment), ws.cell(66, c).number_format
            sc.border = copy.copy(grid)
        ws.merge_cells(start_row=r0, start_column=1, end_row=r0, end_column=10)
        ws.merge_cells(start_row=r0 + 7, start_column=1, end_row=r0 + 7, end_column=6)
        for i, (nm, ft, qt, un, pr, pt) in enumerate(items):
            r = r0 + 2 + i
            vals = [i + 1, nm, ft, qt, un, pr, f"=D{r}*F{r}", "设备供应", pt, None]
            for c in range(1, 11):
                dc = ws.cell(r, c, vals[c - 1])
                df = copy.copy(ws.cell(61, c).font)
                df.name, df.sz = "微软雅黑", body_sz
                dc.font, dc.fill = df, copy.copy(ws.cell(61, c).fill)
                dc.alignment, dc.number_format = copy.copy(ws.cell(61, c).alignment), ws.cell(61, c).number_format
                dc.border = copy.copy(grid)
        ws.row_dimensions[r0].height, ws.row_dimensions[r0 + 1].height, ws.row_dimensions[r0 + 7].height = row_h(59), row_h(60), row_h(66)

    f122 = ws["F122"].value
    if isinstance(f122, str) and f122.startswith("="):
        miss = [ref for ref, ri in (("G76", 76), ("G86", 86)) if not has_ref(f122, 7, ri)]
        if miss:
            ws["F122"].value = (f122[:f122.rfind(")")] + "," + ",".join(miss) + f122[f122.rfind(")"):]) if ("SUM(" in f122.upper() and f122.rstrip().endswith(")")) else (f122 + "".join("+" + x for x in miss))
    else:
        ws["F122"].value = "=G66+G76+G86+G96+G106+G116"

    unif = [r for a, b in ((27, 30), (34, 37), (41, 45), (49, 53), (61, 65), (71, 75), (81, 85), (91, 95), (101, 105), (111, 115)) for r in range(a, b + 1)]
    max_r = max(126, ws.max_row)
    for r in range(1, max_r + 1):
        for c in range(1, 11):
            f = copy.copy(ws.cell(r, c).font)
            f.name = "微软雅黑"
            if r in (5, 24, 59, 69, 79, 89, 99, 109, 119):
                f.sz, f.bold = 11, True
            elif r in (6, 25, 60, 70, 80, 90, 100, 110, 120):
                f.sz, f.bold = 10, True
            elif r in unif:
                f.sz = body_sz
            elif 121 <= r <= 124:
                f.sz = ws.cell(r, 1).font.sz or body_sz
            ws.cell(r, c).font = f

    span_w, shadow = {}, set()
    for mr in ws.merged_cells.ranges:
        sw = sum(col_w(c) for c in range(mr.min_col, mr.max_col + 1))
        for r in range(mr.min_row, mr.max_row + 1):
            for c in range(mr.min_col, mr.max_col + 1):
                span_w[(r, c)] = sw
                if (r, c) != (mr.min_row, mr.min_col):
                    shadow.add((r, c))

    def need_h(r, c):
        co, w = ws.cell(r, c), span_w.get((r, c), col_w(c))
        sz = float(co.font.sz or 11.0)
        ln = sum(max(1, math.ceil(u / w)) if u > w + 2 else 1 for seg in str(co.value).split("\n") for u in [sum(2 if ord(ch) > 0x2E80 else 1 for ch in seg)]) if (co.alignment and co.alignment.wrap_text and w > 0) else 1
        return max(1, ln) * sz * 1.3

    det_h = max(24.0, math.ceil(max(need_h(r, c) for r in unif for c in range(1, 11) if (r, c) not in shadow and str(ws.cell(r, c).value or "").strip()) + 0.5))
    for r in unif:
        ws.row_dimensions[r].height = det_h
    t1_h = max(20.0, row_h(7), math.ceil(max(need_h(r, c) for r in range(7, 21) for c in range(1, 11) if (r, c) not in shadow and str(ws.cell(r, c).value or "").strip()) + 0.5))
    for r in range(7, 21):
        ws.row_dimensions[r].height = t1_h
    ws.row_dimensions[22].height = max(95.0, math.ceil(need_h(22, 1) + 2.0))
    skip_r = {1, 22, 31, 38, 46, 54, 96, 116} | set(unif) | set(range(7, 21))
    for r in range(1, max_r + 1):
        if r not in skip_r:
            reqs = [need_h(r, c) for c in range(1, 11) if (r, c) not in shadow and str(ws.cell(r, c).value or "").strip()]
            if reqs and row_h(r) < max(reqs) + 0.5:
                ws.row_dimensions[r].height = math.ceil(max(reqs) + 0.5)

    ws.print_area = None
    ws.row_breaks.brk, ws.col_breaks.brk = [], []
    ws.page_setup.paperSize, ws.page_setup.orientation = ws.PAPERSIZE_A4, ws.ORIENTATION_PORTRAIT
    ws.page_setup.scale, ws.page_setup.fitToWidth, ws.page_setup.fitToHeight = None, 1, 0
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    pm = ws.page_margins
    w_pt = sum(7 * col_w(c) + 5 for c in range(1, 11)) * 0.75
    zoom = min(1.0, ((8.27 - float(pm.left or 0) - float(pm.right or 0)) * 72) / w_pt)
    page_lim = ((11.69 - float(pm.top or 0) - float(pm.bottom or 0)) * 72) / zoom
    starts = [1, 24, 59, 69, 79, 89, 99, 109, 119]
    segs = [(starts[i], (starts[i + 1] - 1) if i + 1 < len(starts) else max_r) for i in range(len(starts))]
    if max(sum(row_h(r) for r in range(a, b + 1)) for a, b in segs) > page_lim * 0.90:
        pm.top = pm.bottom = 0.35
        page_lim = ((11.69 - 0.70) * 72) / zoom
    used = 0.0
    for a, b in segs:
        sh = sum(row_h(r) for r in range(a, b + 1))
        if used > 0 and used + sh > page_lim * 0.90:
            ws.row_breaks.append(Break(id=a - 1))
            used = 0.0
        used += sh
    wb.save(out_path)

    vals = {(s.title, c.coordinate): c.value for s in load_workbook(in_path, data_only=True).worksheets for rw in s.iter_rows() for c in rw if c.value is not None}
    with tempfile.TemporaryDirectory() as td:
        lo = shutil.which("soffice") or shutil.which("libreoffice")
        if lo:
            subprocess.run([lo, f"-env:UserInstallation=file://{td}/p", "--headless", "--convert-to", "xlsx", "--outdir", td, out_path], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=60)
            vals.update({(s.title, c.coordinate): c.value for s in load_workbook(os.path.join(td, os.path.basename(out_path)), data_only=True).worksheets for rw in s.iter_rows() for c in rw if c.value is not None})

    ns_m, ns_r = "http://schemas.openxmlformats.org/spreadsheetml/2006/main", "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
    with zipfile.ZipFile(out_path, "r") as zin:
        entries = {n: zin.read(n) for n in zin.namelist()}
    rmap = {el.get("Id"): el.get("Target") for el in etree.fromstring(entries["xl/_rels/workbook.xml.rels"])}
    for sh in etree.fromstring(entries["xl/workbook.xml"]).findall(f".//{{{ns_m}}}sheet"):
        tgt = rmap.get(sh.get(f"{{{ns_r}}}id"), "")
        zp = tgt.lstrip("/") if tgt.startswith("/") else posixpath.normpath(posixpath.join("xl", tgt))
        if zp not in entries:
            continue
        root = etree.fromstring(entries[zp])
        # Preserve the original Excel data-bar annotations that openpyxl drops on save.
        with zipfile.ZipFile(in_path) as original:
            source_sheet = etree.fromstring(original.read(zp))
        for original_cf in source_sheet.findall(f"{{{ns_m}}}conditionalFormatting"):
            target_cf = root.find(f"{{{ns_m}}}conditionalFormatting[@sqref='{original_cf.get('sqref')}']")
            if target_cf is not None:
                root.replace(target_cf, copy.deepcopy(original_cf))
        source_ext = source_sheet.find(f"{{{ns_m}}}extLst")
        if source_ext is not None:
            root.append(copy.deepcopy(source_ext))
        for ce in root.findall(f".//{{{ns_m}}}c"):
            fe = ce.find(f"{{{ns_m}}}f")
            val = vals.get((sh.get("name"), ce.get("r"))) if fe is not None else None
            if val is None:
                continue
            for old in ce.findall(f"{{{ns_m}}}v"):
                ce.remove(old)
            ve = etree.Element(f"{{{ns_m}}}v")
            if isinstance(val, bool):
                ce.set("t", "b")
                ve.text = "1" if val else "0"
            elif isinstance(val, (int, float)):
                ce.attrib.pop("t", None)
                ve.text = str(int(val)) if isinstance(val, float) and val.is_integer() else str(val)
            elif isinstance(val, (datetime.datetime, datetime.date)):
                ce.attrib.pop("t", None)
                ve.text = str(to_excel(val))
            else:
                ce.set("t", "e" if str(val).startswith("#") else "str")
                ve.text = str(val)
            ce.insert(list(ce).index(fe) + 1, ve)
        entries[zp] = etree.tostring(root, xml_declaration=True, encoding="UTF-8")
    with zipfile.ZipFile(out_path, "w", zipfile.ZIP_DEFLATED) as zout:
        for n, data in entries.items():
            zout.writestr(n, data)


if __name__ == "__main__":
    solve(*(sys.argv[1:3]))
