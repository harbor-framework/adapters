"""Create one linked, two-level achievement chart on each class worksheet."""

import colorsys
import posixpath
import re
import sys
import zipfile
from pathlib import Path
from xml.sax.saxutils import escape

from lxml import etree as ET

SS = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
REL = "http://schemas.openxmlformats.org/package/2006/relationships"
CT = "http://schemas.openxmlformats.org/package/2006/content-types"
XDR = "http://schemas.openxmlformats.org/drawingml/2006/spreadsheetDrawing"
AFTER_DRAWING = {
    f"{{{SS}}}{t}"
    for t in (
        "legacyDrawing",
        "legacyDrawingHF",
        "drawingHF",
        "picture",
        "oleObjects",
        "controls",
        "webPublishItems",
        "tableParts",
        "extLst",
    )
}
HUES = (195.0, 150.0, 38.0, 14.0, 225.0, 280.0)


def col_idx(s: str) -> int:
    n = 0
    for ch in s:
        n = n * 26 + (ord(ch.upper()) - 64)
    return n


def col_let(n: int) -> str:
    s = ""
    while n:
        n, rem = divmod(n - 1, 26)
        s = chr(65 + rem) + s
    return s


def hsv_hex(h_deg: float, s: float, v: float) -> str:
    r, g, b = colorsys.hsv_to_rgb((h_deg % 360.0) / 360.0, s, v)
    return f"{round(r * 255):02X}{round(g * 255):02X}{round(b * 255):02X}"


def fmt_num(v: float) -> str:
    return str(int(round(v))) if abs(v - round(v)) < 1e-9 else f"{v:g}"


def resolve_part(base: str, target: str) -> str:
    return (
        target.lstrip("/")
        if target.startswith("/")
        else posixpath.normpath(posixpath.join(posixpath.dirname(base), target))
    )


def read_sheet_cells(
    root: ET._Element, sst: list[str]
) -> tuple[dict, list[tuple[int, int]]]:
    cells = {}
    for cell in root.findall(f".//{{{SS}}}sheetData/{{{SS}}}row/{{{SS}}}c"):
        m = re.match(r"([A-Za-z]+)(\d+)$", cell.get("r") or "")
        if not m:
            continue
        rc, ctype = (int(m.group(2)), col_idx(m.group(1))), cell.get("t")
        vn, isn = cell.find(f"{{{SS}}}v"), cell.find(f"{{{SS}}}is")
        txt, num = "", 0.0
        if ctype == "s" and vn is not None and vn.text:
            txt = sst[int(vn.text)]
        elif ctype == "inlineStr" and isn is not None:
            txt = "".join(t.text or "" for t in isn.iter(f"{{{SS}}}t"))
        elif vn is not None and vn.text is not None:
            txt = vn.text
            if ctype != "str":
                try:
                    num = float(vn.text)
                except ValueError:
                    pass
        cells[rc] = (txt.strip(), num)
    spans = []
    for mc in root.findall(f".//{{{SS}}}mergeCells/{{{SS}}}mergeCell"):
        m = re.match(r"([A-Za-z]+)(\d+):([A-Za-z]+)(\d+)$", mc.get("ref") or "")
        if m and int(m.group(2)) == 1 and int(m.group(4)) == 1:
            spans.append((col_idx(m.group(1)), col_idx(m.group(3))))
    spans.sort()
    return cells, spans


def make_ser_xml(
    idx: int,
    tx_ref: str,
    tx_val: str,
    cat_ref: str,
    cats: list[str],
    val_ref: str,
    vals: list[float],
    colors: list[str],
    inner: bool,
) -> str:
    dpts = "".join(
        f'<c:dPt><c:idx val="{i}"/><c:spPr><a:solidFill><a:srgbClr val="{c}"/></a:solidFill>'
        f'<a:ln w="9525"><a:solidFill><a:srgbClr val="FFFFFF"/></a:solidFill></a:ln></c:spPr></c:dPt>'
        for i, c in enumerate(colors)
    )
    c_pts = "".join(
        f'<c:pt idx="{i}"><c:v>{escape(k)}</c:v></c:pt>' for i, k in enumerate(cats)
    )
    v_pts = "".join(
        f'<c:pt idx="{i}"><c:v>{fmt_num(v)}</c:v></c:pt>' for i, v in enumerate(vals)
    )
    sz, b, clr, sc = (
        ("900", "1", "FFFFFF", "1") if inner else ("800", "0", "1F2D3D", "0")
    )
    return (
        f'<c:ser><c:idx val="{idx}"/><c:order val="{idx}"/>'
        f'<c:tx><c:strRef><c:f>{escape(tx_ref)}</c:f><c:strCache><c:ptCount val="1"/>'
        f'<c:pt idx="0"><c:v>{escape(tx_val)}</c:v></c:pt></c:strCache></c:strRef></c:tx>'
        f'<c:spPr><a:ln w="9525"><a:solidFill><a:srgbClr val="FFFFFF"/></a:solidFill></a:ln></c:spPr>'
        f"{dpts}<c:dLbls><c:txPr><a:bodyPr/><a:lstStyle/><a:p><a:pPr>"
        f'<a:defRPr sz="{sz}" b="{b}"><a:solidFill><a:srgbClr val="{clr}"/></a:solidFill></a:defRPr>'
        f'</a:pPr><a:endParaRPr lang="zh-CN"/></a:p></c:txPr>'
        f'<c:showLegendKey val="0"/><c:showVal val="1"/><c:showCatName val="{sc}"/>'
        f'<c:showSerName val="0"/><c:showPercent val="0"/><c:showBubbleSize val="0"/>'
        f'<c:showLeaderLines val="1"/></c:dLbls>'
        f'<c:cat><c:strRef><c:f>{escape(cat_ref)}</c:f><c:strCache><c:ptCount val="{len(cats)}"/>'
        f"{c_pts}</c:strCache></c:strRef></c:cat>"
        f"<c:val><c:numRef><c:f>{escape(val_ref)}</c:f><c:numCache><c:formatCode>General</c:formatCode>"
        f'<c:ptCount val="{len(vals)}"/>{v_pts}</c:numCache></c:numRef></c:val></c:ser>'
    )


def build_chart_bytes(
    sheet_name: str,
    cats: list[str],
    in_vals: list[float],
    out_cats: list[str],
    out_vals: list[float],
) -> bytes:
    qs = sheet_name.replace("'", "''")
    in_clrs = [hsv_hex(HUES[i % len(HUES)], 0.72, 0.76) for i in range(len(cats))]
    shades = ((0.66, 0.83), (0.54, 0.88), (0.41, 0.93), (0.28, 0.97))
    out_clrs = [
        hsv_hex(HUES[i % len(HUES)], s, v) for i in range(len(cats)) for s, v in shades
    ]
    s0 = make_ser_xml(
        0,
        f"'{qs}'!$S$9",
        "探究表现",
        f"'{qs}'!$S$10:$S${9 + len(cats)}",
        cats,
        f"'{qs}'!$T$10:$T${9 + len(cats)}",
        in_vals,
        in_clrs,
        True,
    )
    s1 = make_ser_xml(
        1,
        f"'{qs}'!$U$9",
        "能力层级",
        f"'{qs}'!$U$10:$U${9 + len(out_cats)}",
        out_cats,
        f"'{qs}'!$V$10:$V${9 + len(out_cats)}",
        out_vals,
        out_clrs,
        False,
    )
    hide = "".join(
        f'<c:legendEntry><c:idx val="{k}"/><c:delete val="1"/></c:legendEntry>'
        for k in range(len(cats), len(out_cats))
    )
    title = escape(f"{sheet_name} 探究成绩多类别嵌套饼图")
    tier_key = escape("外圈由深到浅：" + "、".join(out_cats[:4]))
    xml = (
        '<c:chartSpace xmlns:c="http://schemas.openxmlformats.org/drawingml/2006/chart" '
        'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
        'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
        '<c:date1904 val="0"/><c:lang val="zh-CN"/><c:roundedCorners val="0"/><c:chart>'
        "<c:title><c:tx><c:rich><a:bodyPr/><a:lstStyle/><a:p><a:pPr>"
        '<a:defRPr sz="1400" b="1"><a:solidFill><a:srgbClr val="174A55"/></a:solidFill></a:defRPr></a:pPr>'
        f'<a:r><a:rPr lang="zh-CN" sz="1400" b="1"><a:solidFill><a:srgbClr val="174A55"/></a:solidFill>'
        f'</a:rPr><a:t>{title}</a:t></a:r></a:p><a:p><a:r><a:rPr lang="zh-CN" sz="900"/><a:t>{tier_key}</a:t></a:r></a:p></c:rich></c:tx><c:overlay val="0"/></c:title>'
        f'<c:autoTitleDeleted val="0"/><c:plotArea><c:layout/><c:doughnutChart><c:varyColors val="1"/>'
        f'{s0}{s1}<c:firstSliceAng val="0"/><c:holeSize val="10"/></c:doughnutChart>'
        "<c:spPr><a:noFill/><a:ln><a:noFill/></a:ln></c:spPr></c:plotArea>"
        f'<c:legend><c:legendPos val="b"/>{hide}<c:overlay val="0"/>'
        '<c:txPr><a:bodyPr/><a:lstStyle/><a:p><a:pPr><a:defRPr sz="900"/></a:pPr>'
        '<a:endParaRPr lang="zh-CN"/></a:p></c:txPr></c:legend>'
        '<c:plotVisOnly val="1"/><c:dispBlanksAs val="gap"/></c:chart>'
        '<c:spPr><a:solidFill><a:srgbClr val="FFFFFF"/></a:solidFill>'
        '<a:ln w="9525"><a:solidFill><a:srgbClr val="D9E2EC"/></a:solidFill></a:ln></c:spPr></c:chartSpace>'
    )
    return ET.tostring(
        ET.fromstring(xml.encode("utf-8")),
        xml_declaration=True,
        encoding="UTF-8",
        standalone=True,
    )


def anchor_el(rid: str, cid: int) -> ET._Element:
    return ET.fromstring(
        (
            f'<xdr:twoCellAnchor xmlns:xdr="{XDR}" xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
            f'xmlns:c="http://schemas.openxmlformats.org/drawingml/2006/chart" xmlns:r="{R}">'
            "<xdr:from><xdr:col>0</xdr:col><xdr:colOff>0</xdr:colOff><xdr:row>8</xdr:row><xdr:rowOff>0</xdr:rowOff></xdr:from>"
            "<xdr:to><xdr:col>12</xdr:col><xdr:colOff>0</xdr:colOff><xdr:row>36</xdr:row><xdr:rowOff>0</xdr:rowOff></xdr:to>"
            f'<xdr:graphicFrame macro=""><xdr:nvGraphicFramePr><xdr:cNvPr id="{cid}" name="Chart {cid}"/>'
            '<xdr:cNvGraphicFramePr/></xdr:nvGraphicFramePr><xdr:xfrm><a:off x="0" y="0"/><a:ext cx="0" cy="0"/></xdr:xfrm>'
            '<a:graphic><a:graphicData uri="http://schemas.openxmlformats.org/drawingml/2006/chart">'
            f'<c:chart r:id="{rid}"/></a:graphicData></a:graphic></xdr:graphicFrame><xdr:clientData/></xdr:twoCellAnchor>'
        ).encode("utf-8")
    )


def put_cell(
    row_el: ET._Element,
    r: int,
    c: int,
    txt: str = "",
    formula: str = "",
    val: float = 0.0,
) -> None:
    el = ET.Element(f"{{{SS}}}c", r=f"{col_let(c)}{r}")
    if formula:
        ET.SubElement(el, f"{{{SS}}}f").text = formula
        ET.SubElement(el, f"{{{SS}}}v").text = fmt_num(val)
    else:
        el.set("t", "inlineStr")
        ET.SubElement(ET.SubElement(el, f"{{{SS}}}is"), f"{{{SS}}}t").text = txt
    row_el.append(el)


def add_rel(rels_bytes: bytes | None, rel_type: str, target: str) -> tuple[str, bytes]:
    root = (
        ET.fromstring(rels_bytes)
        if rels_bytes
        else ET.Element(f"{{{REL}}}Relationships", nsmap={None: REL})
    )
    used = {
        int(m.group(1))
        for el in root
        for m in [re.match(r"rId(\d+)$", el.get("Id") or "")]
        if m
    }
    rid = f"rId{max(used, default=0) + 1}"
    ET.SubElement(root, f"{{{REL}}}Relationship", Id=rid, Type=rel_type, Target=target)
    return rid, ET.tostring(
        root, xml_declaration=True, encoding="UTF-8", standalone=True
    )


def main() -> None:
    in_arg = Path(sys.argv[1]) if len(sys.argv) > 1 else Path("/workspace/input")
    out_arg = Path(sys.argv[2]) if len(sys.argv) > 2 else Path("/workspace/output")
    in_xlsx = (
        in_arg
        if in_arg.is_file()
        else sorted(
            p
            for p in in_arg.iterdir()
            if p.is_file()
            and p.suffix.lower() in (".xlsx", ".xlsm")
            and not p.name.startswith("~$")
        )[0]
    )
    out_xlsx = (
        out_arg
        if out_arg.suffix.lower() in (".xlsx", ".xlsm")
        else (out_arg / in_xlsx.name)
    )
    out_xlsx.parent.mkdir(parents=True, exist_ok=True)

    with zipfile.ZipFile(in_xlsx, "r") as zf:
        files = {name: zf.read(name) for name in zf.namelist()}

    sst = []
    if "xl/sharedStrings.xml" in files:
        for si in ET.fromstring(files["xl/sharedStrings.xml"]).findall(f"{{{SS}}}si"):
            sst.append("".join(t.text or "" for t in si.iter(f"{{{SS}}}t")))

    wb = ET.fromstring(files["xl/workbook.xml"])
    wb_rels = {
        el.get("Id"): resolve_part("xl/workbook.xml", el.get("Target") or "")
        for el in ET.fromstring(files["xl/_rels/workbook.xml.rels"])
    }
    ct_root = ET.fromstring(files["[Content_Types].xml"])
    known_ct = {el.get("PartName") for el in ct_root.findall(f"{{{CT}}}Override")}

    def ensure_override(part: str, ctype: str) -> None:
        if f"/{part}" not in known_ct:
            ET.SubElement(
                ct_root, f"{{{CT}}}Override", PartName=f"/{part}", ContentType=ctype
            )
            known_ct.add(f"/{part}")

    next_d = (
        max(
            [
                int(m.group(1))
                for k in files
                for m in [re.match(r"xl/drawings/drawing(\d+)\.xml$", k)]
                if m
            ],
            default=0,
        )
        + 1
    )
    next_c = (
        max(
            [
                int(m.group(1))
                for k in files
                for m in [re.match(r"xl/charts/chart(\d+)\.xml$", k)]
                if m
            ],
            default=0,
        )
        + 1
    )

    for sh_node in wb.findall(f".//{{{SS}}}sheets/{{{SS}}}sheet"):
        sname = sh_node.get("name") or ""
        spart = wb_rels.get(sh_node.get(f"{{{R}}}id") or "")
        if not spart or spart not in files:
            continue
        sroot = ET.fromstring(files[spart])
        cells, spans = read_sheet_cells(sroot, sst)
        cats = [cells.get((1, c1), ("", 0.0))[0] for c1, _ in spans]
        levels = [cells.get((r, 1), ("", 0.0))[0] for r in range(4, 8)]

        in_vals, in_forms, out_cats, out_vals, out_forms = [], [], [], [], []
        for c1, c2 in spans:
            l1, l2 = col_let(c1), col_let(c2)
            cat_sum = 0.0
            for k, lv in enumerate(levels):
                sr = 4 + k
                v = sum(cells.get((sr, c), ("", 0.0))[1] for c in range(c1, c2 + 1))
                cat_sum += v
                out_cats.append(lv)
                out_vals.append(v)
                out_forms.append(f"SUM({l1}{sr}:{l2}{sr})")
            in_vals.append(cat_sum)
            in_forms.append(f"SUM({l1}4:{l2}7)")

        sdata = sroot.find(f"{{{SS}}}sheetData")
        rmap = {int(r.get("r")): r for r in sdata.findall(f"{{{SS}}}row") if r.get("r")}

        def get_row(rnum: int) -> ET._Element:
            if rnum in rmap:
                rmap[rnum].attrib.pop("spans", None)
                return rmap[rnum]
            rel = ET.Element(f"{{{SS}}}row", r=str(rnum))
            idx = next(
                (i for i, ch in enumerate(sdata) if int(ch.get("r") or 0) > rnum),
                len(sdata),
            )
            sdata.insert(idx, rel)
            rmap[rnum] = rel
            return rel

        r9 = get_row(9)
        for col, hdr in (
            (19, "探究表现"),
            (20, "人数"),
            (21, "能力层级"),
            (22, "人数"),
        ):
            put_cell(r9, 9, col, txt=hdr)
        for idx in range(len(out_cats)):
            rn = 10 + idx
            rel = get_row(rn)
            if idx < len(cats):
                put_cell(rel, rn, 19, txt=cats[idx])
                put_cell(rel, rn, 20, formula=in_forms[idx], val=in_vals[idx])
            put_cell(rel, rn, 21, txt=out_cats[idx])
            put_cell(rel, rn, 22, formula=out_forms[idx], val=out_vals[idx])

        dim = sroot.find(f"{{{SS}}}dimension")
        if dim is not None:
            dim.set("ref", f"A1:V{9 + len(out_cats)}")

        cpart = f"xl/charts/chart{next_c}.xml"
        files[cpart] = build_chart_bytes(sname, cats, in_vals, out_cats, out_vals)
        ensure_override(
            cpart, "application/vnd.openxmlformats-officedocument.drawingml.chart+xml"
        )

        srels_part = posixpath.join(
            posixpath.dirname(spart), "_rels", posixpath.basename(spart) + ".rels"
        )
        d_el = sroot.find(f"{{{SS}}}drawing")
        if d_el is not None and srels_part in files:
            srels_map = {
                el.get("Id"): resolve_part(spart, el.get("Target") or "")
                for el in ET.fromstring(files[srels_part])
            }
            dpart = srels_map[d_el.get(f"{{{R}}}id")]
            droot = ET.fromstring(files[dpart])
        else:
            dpart = f"xl/drawings/drawing{next_d}.xml"
            next_d += 1
            drid, files[srels_part] = add_rel(
                files.get(srels_part),
                "http://schemas.openxmlformats.org/officeDocument/2006/relationships/drawing",
                posixpath.relpath(dpart, posixpath.dirname(spart)),
            )
            d_el = ET.Element(f"{{{SS}}}drawing")
            d_el.set(f"{{{R}}}id", drid)
            ins = next(
                (i for i, ch in enumerate(sroot) if ch.tag in AFTER_DRAWING), len(sroot)
            )
            sroot.insert(ins, d_el)
            droot = ET.Element(
                f"{{{XDR}}}wsDr",
                nsmap={
                    "xdr": XDR,
                    "a": "http://schemas.openxmlformats.org/drawingml/2006/main",
                    "r": R,
                },
            )
            ensure_override(
                dpart, "application/vnd.openxmlformats-officedocument.drawing+xml"
            )

        drels_part = posixpath.join(
            posixpath.dirname(dpart), "_rels", posixpath.basename(dpart) + ".rels"
        )
        crid, files[drels_part] = add_rel(
            files.get(drels_part),
            "http://schemas.openxmlformats.org/officeDocument/2006/relationships/chart",
            posixpath.relpath(cpart, posixpath.dirname(dpart)),
        )
        droot.append(anchor_el(crid, next_c + 1))
        files[dpart] = ET.tostring(
            droot, xml_declaration=True, encoding="UTF-8", standalone=True
        )
        files[spart] = ET.tostring(
            sroot, xml_declaration=True, encoding="UTF-8", standalone=True
        )
        next_c += 1

    files["[Content_Types].xml"] = ET.tostring(
        ct_root, xml_declaration=True, encoding="UTF-8", standalone=True
    )
    with zipfile.ZipFile(out_xlsx, "w", zipfile.ZIP_DEFLATED) as zout:
        for name, data in files.items():
            zout.writestr(name, data)


if __name__ == "__main__":
    main()
