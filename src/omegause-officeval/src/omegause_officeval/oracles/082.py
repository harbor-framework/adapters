"""Link checkbox controls on the label grid to a compact selection summary."""

import io
import sys
import zipfile
from copy import copy
from pathlib import Path

from lxml import etree
from openpyxl import load_workbook
from openpyxl.styles import Alignment, Border

SHEET_NAME = "标签维度表"
TICK_CHARS = "□☑☐■◻◼✓✔√"
MAIN_NS = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
DOC_REL_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
PKG_REL_NS = "http://schemas.openxmlformats.org/package/2006/relationships"
CT_NS = "http://schemas.openxmlformats.org/package/2006/content-types"
VML_REL_TYPE = (
    "http://schemas.openxmlformats.org/officeDocument/2006/relationships/vmlDrawing"
)
VML_CT = "application/vnd.openxmlformats-officedocument.vmlDrawing"
AFTER_LEGACY = {
    "legacyDrawingHF",
    "picture",
    "oleObjects",
    "controls",
    "webPublishItems",
    "tableParts",
    "extLst",
}


def _build_vml(checkboxes, col_widths, row_heights):
    col_px = {c: round(w * 7 + 5) for c, w in col_widths.items()}
    lines = [
        '<xml xmlns:v="urn:schemas-microsoft-com:vml"',
        ' xmlns:o="urn:schemas-microsoft-com:office:office"',
        ' xmlns:x="urn:schemas-microsoft-com:office:excel">',
        ' <o:shapelayout v:ext="edit"><o:idmap v:ext="edit" data="1"/></o:shapelayout>',
        ' <v:shapetype id="_x0000_t201" coordsize="21600,21600" o:spt="201" path="m,l,21600r21600,l21600,xe">',
        '  <v:stroke joinstyle="miter"/>',
        '  <v:path shadowok="f" o:extrusionok="f" strokeok="f" fillok="f" o:connecttype="rect"/>',
        '  <o:lock v:ext="edit" shapetype="t"/>',
        " </v:shapetype>",
    ]
    for idx, (r, c, link_ref) in enumerate(checkboxes):
        left_pt = sum(col_px.get(k, 64) * 0.75 for k in range(1, c)) + 3.0
        top_pt = sum(row_heights.get(k, 14.25) for k in range(1, r)) + 3.75
        lines.extend(
            [
                (
                    f' <v:shape id="_x0000_s{1025 + idx}" type="#_x0000_t201"'
                    f' style="position:absolute;margin-left:{left_pt:.2f}pt;margin-top:{top_pt:.2f}pt;'
                    f'width:14.25pt;height:14.25pt;z-index:{idx + 1};mso-wrap-style:tight"'
                    ' filled="f" stroked="f" o:insetmode="auto">'
                ),
                '  <v:textbox style="mso-direction-alt:auto" o:singleclick="f"><div style="text-align:left"></div></v:textbox>',
                '  <x:ClientData ObjectType="Checkbox">',
                f"   <x:Anchor>{c - 1}, 4, {r - 1}, 5, {c - 1}, 23, {r - 1}, 24</x:Anchor>",
                "   <x:AutoFill>False</x:AutoFill>",
                f"   <x:FmlaLink>{link_ref}</x:FmlaLink>",
                "   <x:NoThreeD/>",
                "  </x:ClientData>",
                " </v:shape>",
            ]
        )
    lines.append("</xml>")
    return "\n".join(lines).encode("utf-8")


def solve(in_dir: Path, out_dir: Path) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    (in_file,) = in_dir.glob("*.xlsx")
    out_file = out_dir / in_file.name

    wb = load_workbook(in_file)
    ws = wb[SHEET_NAME] if SHEET_NAME in wb.sheetnames else wb.worksheets[0]

    ws.column_dimensions.group("D", "E", hidden=True)
    ws.column_dimensions["I"].width = max(24, ws.column_dimensions["I"].width)
    checkboxes = []
    for r in range(5, 69):
        for c, link_col, link_let in ((2, 4, "D"), (3, 5, "E")):
            cell = ws.cell(r, c)
            clean = str(cell.value or "")
            for ch in TICK_CHARS:
                clean = clean.replace(ch, "")
            clean = clean.strip()
            if clean:
                cell.value = clean
                al = cell.alignment
                cell.alignment = Alignment(
                    horizontal="left",
                    vertical=(al.vertical if al and al.vertical else "center"),
                    wrap_text=True,
                    indent=2,
                )
                ws.cell(r, link_col, False)
                checkboxes.append((r, c, f"${link_let}${r}"))

    b_first, b_mid = copy(ws.cell(5, 9).border), copy(ws.cell(6, 9).border)
    b_last = copy(b_mid)
    for r_chk in range(75, 67, -1):
        bc = ws.cell(r_chk, 9).border
        if bc and bc.bottom and bc.bottom.style:
            b_last = Border(
                left=copy(b_mid.left),
                right=copy(b_mid.right),
                top=copy(b_mid.top),
                bottom=copy(bc.bottom),
            )
            ws.cell(r_chk, 9).border = copy(b_mid)
            break
    base_al = ws.cell(5, 9).alignment
    sum_al = Alignment(
        horizontal=(base_al.horizontal if base_al and base_al.horizontal else "left"),
        vertical=(base_al.vertical if base_al and base_al.vertical else "center"),
        wrap_text=True,
    )
    sum_font, sum_fill = copy(ws.cell(5, 2).font), copy(ws.cell(6, 9).fill)
    for r in range(5, 131):
        if r > 68 and ws.row_dimensions[r].height is None:
            ws.row_dimensions[r].height = 22
        k_expr = (
            f"_xlfn.AGGREGATE(15,6,(2*(ROW($D$5:$E$68)-4)+(COLUMN($D$5:$E$68)-4))"
            f'/(($D$5:$E$68=TRUE)*($B$5:$C$68<>"")),ROWS($I$5:I{r}))'
        )
        sc = ws.cell(r, 9)
        sc.value = f'=IFERROR(INDEX($A$5:$A$68,INT({k_expr}/2))&"："&INDEX($B$5:$C$68,INT({k_expr}/2),MOD({k_expr},2)+1),"")'
        sc.font, sc.fill, sc.alignment = copy(sum_font), copy(sum_fill), copy(sum_al)
        sc.border = copy(b_first if r == 5 else (b_last if r == 130 else b_mid))

    wb.calculation.fullCalcOnLoad = True
    col_widths = {
        1: ws.column_dimensions["A"].width,
        2: ws.column_dimensions["B"].width,
    }
    row_heights = {r: float(ws.row_dimensions[r].height or 14.25) for r in range(1, 70)}
    vml_bytes = _build_vml(checkboxes, col_widths, row_heights)

    buf = io.BytesIO()
    wb.save(buf)
    with zipfile.ZipFile(io.BytesIO(buf.getvalue()), "r") as zin:
        entries = {name: zin.read(name) for name in zin.namelist()}

    rels_path = "xl/worksheets/_rels/sheet1.xml.rels"
    rels_root = (
        etree.fromstring(entries[rels_path])
        if rels_path in entries
        else etree.Element(f"{{{PKG_REL_NS}}}Relationships")
    )
    used_rids = {el.get("Id") for el in rels_root}
    rid_num = next(i for i in range(1, 1000) if f"rId{i}" not in used_rids)
    vml_rid = f"rId{rid_num}"
    etree.SubElement(
        rels_root,
        f"{{{PKG_REL_NS}}}Relationship",
        Id=vml_rid,
        Type=VML_REL_TYPE,
        Target="../drawings/vmlDrawing1.vml",
    )
    entries[rels_path] = etree.tostring(
        rels_root, xml_declaration=True, encoding="UTF-8", standalone=True
    )

    s_root = etree.fromstring(entries["xl/worksheets/sheet1.xml"])
    leg = etree.Element(f"{{{MAIN_NS}}}legacyDrawing")
    leg.set(f"{{{DOC_REL_NS}}}id", vml_rid)
    ins_at = next(
        (i for i, ch in enumerate(s_root) if etree.QName(ch).localname in AFTER_LEGACY),
        len(s_root),
    )
    s_root.insert(ins_at, leg)
    entries["xl/worksheets/sheet1.xml"] = etree.tostring(
        s_root, xml_declaration=True, encoding="UTF-8", standalone=True
    )

    ct_root = etree.fromstring(entries["[Content_Types].xml"])
    if not any((el.get("Extension") or "").lower() == "vml" for el in ct_root):
        ct_root.insert(
            0, etree.Element(f"{{{CT_NS}}}Default", Extension="vml", ContentType=VML_CT)
        )
    entries["[Content_Types].xml"] = etree.tostring(
        ct_root, xml_declaration=True, encoding="UTF-8", standalone=True
    )
    entries["xl/drawings/vmlDrawing1.vml"] = vml_bytes

    with zipfile.ZipFile(out_file, "w", zipfile.ZIP_DEFLATED) as zout:
        for name, data in entries.items():
            zout.writestr(name, data)


if __name__ == "__main__":
    solve(
        Path(sys.argv[1]) if len(sys.argv) > 1 else Path("/workspace/input"),
        Path(sys.argv[2]) if len(sys.argv) > 2 else Path("/workspace/output"),
    )
