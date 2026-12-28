"""Extend the presentation with an editable table and seven trend lines from the source workbook."""

import copy
import os
import sys

import openpyxl
from lxml import etree
from pptx import Presentation
from pptx.chart.data import CategoryChartData
from pptx.dml.color import RGBColor
from pptx.enum.chart import XL_CHART_TYPE, XL_LEGEND_POSITION, XL_MARKER_STYLE
from pptx.enum.text import PP_ALIGN
from pptx.util import Emu, Pt

A_NS = "http://schemas.openxmlformats.org/drawingml/2006/main"
C_NS = "http://schemas.openxmlformats.org/drawingml/2006/chart"
P_NS = "http://schemas.openxmlformats.org/presentationml/2006/main"
STYLE_ID = "{5C22544A-7EE6-4342-B048-85BDC9FD1C3A}"
PALETTE = ["2F66A4", "D9962A", "7453AA", "269B91", "D96B27", "5B9BD5", "8C56A8"]


def find_input(folder, filename, ext):
    exact = os.path.join(folder, filename)
    if os.path.isfile(exact):
        return exact
    for name in sorted(os.listdir(folder)):
        if name.lower().endswith(ext) and not name.startswith("~$"):
            return os.path.join(folder, name)
    raise FileNotFoundError(f"Missing {ext} input in {folder}")


def fmt_num(val):
    f = float(val)
    return f"{f:.1f}" if abs(round(f, 1) - f) < 1e-6 else f"{f:g}"


def set_para_text(
    para, text, sz_pt, color_hex, bold=False, align=None, font="微软雅黑"
):
    r = para.add_run()
    r.text = text
    r.font.name = font
    r.font.size = Pt(sz_pt)
    r.font.bold = bold
    r.font.color.rgb = RGBColor.from_string(color_hex)
    if align is not None:
        para.alignment = align
    rPr = r._r.find(f"{{{A_NS}}}rPr")
    latin = rPr.find(f"{{{A_NS}}}latin") if rPr is not None else None
    if latin is not None:
        latin.addnext(etree.Element(f"{{{A_NS}}}ea", typeface=font))


def add_textbox(slide, left, top, width, height, text, sz_pt, color_hex, bold=False):
    sh = slide.shapes.add_textbox(left, top, width, height)
    tf = sh.text_frame
    tf.clear()
    tf.word_wrap = False
    set_para_text(tf.paragraphs[0], text, sz_pt, color_hex, bold=bold)


def new_decorated_slide(prs, ref_slide):
    slide = prs.slides.add_slide(ref_slide.slide_layout)
    for sh in list(slide.shapes):
        sh._element.getparent().remove(sh._element)
    next_id = 2
    for sh in ref_slide.shapes:
        geom = sh._element.find(f".//{{{A_NS}}}prstGeom")
        if geom is not None and geom.get("prst") == "parallelogram":
            el = copy.deepcopy(sh._element)
            cNvPr = el.find(f".//{{{P_NS}}}cNvPr")
            if cNvPr is not None:
                cNvPr.set("id", str(next_id))
                next_id += 1
            slide.shapes._spTree.append(el)
    return slide


def main():
    in_dir = sys.argv[1] if len(sys.argv) > 1 else "/workspace/input"
    out_dir = sys.argv[2] if len(sys.argv) > 2 else "/workspace/output"
    os.makedirs(out_dir, exist_ok=True)

    xlsx_path = find_input(in_dir, "PPT相关不同数据表.xlsx", ".xlsx")
    pptx_path = find_input(in_dir, "表格图表关联数据.pptx", ".pptx")

    wb = openpyxl.load_workbook(xlsx_path, data_only=True)
    raw = [
        r
        for r in wb.active.iter_rows(values_only=True)
        if any(v is not None for v in r)
    ]
    headers = [str(c).strip() for c in raw[0] if c is not None]
    n_cols = len(headers)
    data = [r[:n_cols] for r in raw[1:] if isinstance(r[0], (int, float))]

    prs = Presentation(pptx_path)
    slide1 = prs.slides[0]
    s1_tbl = next((sh.table._tbl for sh in slide1.shapes if sh.has_table), None)
    s1_trs = s1_tbl.findall(f"{{{A_NS}}}tr") if s1_tbl is not None else []
    zebra = ["F2F7F9", "FFFFFF"]
    if len(s1_trs) >= 3:
        c1 = (
            s1_trs[1]
            .findall(f"{{{A_NS}}}tc")[1]
            .find(f"{{{A_NS}}}tcPr/{{{A_NS}}}solidFill/{{{A_NS}}}srgbClr")
        )
        c2 = (
            s1_trs[2]
            .findall(f"{{{A_NS}}}tc")[1]
            .find(f"{{{A_NS}}}tcPr/{{{A_NS}}}solidFill/{{{A_NS}}}srgbClr")
        )
        if c1 is not None and c2 is not None and c1.get("val") and c2.get("val"):
            zebra = [c1.get("val").upper(), c2.get("val").upper()]

    # Slide 5: 10x8 native table matching Slides 1 & 3
    slide5 = new_decorated_slide(prs, slide1)
    add_textbox(
        slide5,
        502920,
        459105,
        7772400,
        434975,
        "门店数字化与绿色运营关联指标",
        24,
        "233142",
        bold=True,
    )
    tbl_sh = slide5.shapes.add_table(
        len(data) + 1, n_cols, 609600, 1078992, 10972800, 4736592
    )
    tbl = tbl_sh.table
    tbl_el = tbl._tbl
    tbl_pr = tbl_el.find(f"{{{A_NS}}}tblPr")
    tbl_pr.set("firstRow", "1")
    tbl_pr.set("bandRow", "1")
    st_el = tbl_pr.find(f"{{{A_NS}}}tableStyleId")
    if st_el is None:
        st_el = etree.SubElement(tbl_pr, f"{{{A_NS}}}tableStyleId")
    st_el.text = STYLE_ID

    tbl.columns[0].width = 682800
    for ci in range(1, n_cols):
        tbl.columns[ci].width = 1470000
    for ri, tr in enumerate(tbl_el.findall(f"{{{A_NS}}}tr")):
        if ri < len(s1_trs) and s1_trs[ri].get("h"):
            tr.set("h", s1_trs[ri].get("h"))

    for ri in range(len(data) + 1):
        for ci in range(n_cols):
            cell = tbl.cell(ri, ci)
            tf = cell.text_frame
            tf.clear()
            tf.word_wrap = False
            is_hdr = ri == 0
            txt = (
                headers[ci]
                if is_hdr
                else (
                    str(int(data[ri - 1][0])) if ci == 0 else fmt_num(data[ri - 1][ci])
                )
            )
            set_para_text(
                tf.paragraphs[0],
                txt,
                11 if is_hdr else 9.5,
                "FFFFFF" if is_hdr else "233142",
                bold=is_hdr,
                align=PP_ALIGN.CENTER,
            )
            fill = (
                "2F66A4" if is_hdr else ("EBF1F7" if ci == 0 else zebra[(ri - 1) % 2])
            )
            tcPr = cell._tc.find(f"{{{A_NS}}}tcPr")
            tcPr.clear()
            for k, v in (
                ("anchor", "ctr"),
                ("marL", "36000"),
                ("marR", "36000"),
                ("marT", "18000"),
                ("marB", "18000"),
            ):
                tcPr.set(k, v)
            for tag in ("lnL", "lnR", "lnT", "lnB"):
                ln = etree.SubElement(
                    tcPr,
                    f"{{{A_NS}}}{tag}",
                    w="6350",
                    cap="flat",
                    cmpd="sng",
                    algn="ctr",
                )
                etree.SubElement(
                    etree.SubElement(ln, f"{{{A_NS}}}solidFill"),
                    f"{{{A_NS}}}srgbClr",
                    val="D6E0E8",
                )
            etree.SubElement(
                etree.SubElement(tcPr, f"{{{A_NS}}}solidFill"),
                f"{{{A_NS}}}srgbClr",
                val=fill,
            )

    add_textbox(
        slide5,
        502920,
        5925312,
        7772400,
        201168,
        "单位：前6项指标为百分比（%），运营协同指数为综合指数（0–100）。",
        8,
        "607080",
    )

    # Slide 6: 7-series native line chart with markers matching Slides 2 & 4
    slide6 = new_decorated_slide(prs, slide1)
    add_textbox(
        slide6,
        502920,
        459105,
        7772400,
        434975,
        "门店数字化与绿色运营关联指标趋势",
        24,
        "233142",
        bold=True,
    )
    cd = CategoryChartData()
    cd.categories = [str(int(r[0])) for r in data]
    for ci in range(1, n_cols):
        cd.add_series(headers[ci], [float(r[ci]) for r in data])

    chart = slide6.shapes.add_chart(
        XL_CHART_TYPE.LINE_MARKERS, 676656, 1033271, 10744200, 4800600, cd
    ).chart
    chart.has_title = False
    c_chart = chart._chartSpace.find(f"{{{C_NS}}}chart")
    for t in c_chart.findall(f"{{{C_NS}}}title"):
        c_chart.remove(t)
    atd = c_chart.find(f"{{{C_NS}}}autoTitleDeleted")
    if atd is None:
        atd = etree.Element(f"{{{C_NS}}}autoTitleDeleted")
        c_chart.insert(0, atd)
    atd.set("val", "1")

    chart.has_legend = True
    chart.legend.position = XL_LEGEND_POSITION.BOTTOM
    chart.legend.include_in_layout = False
    chart.legend.font.name = "微软雅黑"
    chart.legend.font.size = Pt(9.5)

    chart.value_axis.minimum_scale = 0.0
    chart.value_axis.maximum_scale = 100.0
    chart.value_axis.major_unit = 20.0
    chart.value_axis.tick_labels.font.name = "微软雅黑"
    chart.value_axis.tick_labels.font.size = Pt(9)
    chart.category_axis.tick_labels.font.name = "微软雅黑"
    chart.category_axis.tick_labels.font.size = Pt(9)

    for idx, ser in enumerate(chart.series):
        col = RGBColor.from_string(PALETTE[idx % len(PALETTE)])
        ser.format.line.width = Emu(28575)
        ser.format.line.color.rgb = col
        ser.marker.style = XL_MARKER_STYLE.DIAMOND
        ser.marker.size = 7
        ser.marker.format.fill.solid()
        ser.marker.format.fill.fore_color.rgb = col
        ser.marker.format.line.color.rgb = col

    for lat in chart._chartSpace.findall(f".//{{{A_NS}}}latin"):
        lat.addnext(etree.Element(f"{{{A_NS}}}ea", typeface="微软雅黑"))

    br, bc = max(
        ((ri, ci) for ri in range(len(data)) for ci in range(1, n_cols)),
        key=lambda rc: float(data[rc[0]][rc[1]]),
    )
    m_name = headers[bc].split("（")[0].split("(")[0].strip()
    add_textbox(
        slide6,
        502920,
        5925312,
        7772400,
        201168,
        f"最高点：{m_name}在{int(data[br][0])}年达到 {fmt_num(data[br][bc])}",
        9,
        "607080",
    )

    prs.save(os.path.join(out_dir, os.path.basename(pptx_path)))


if __name__ == "__main__":
    main()
