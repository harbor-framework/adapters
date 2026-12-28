"""Adapt the supplied A3 answer sheet while preserving its editable VML and tables."""

import os
import sys
import zipfile
from lxml import etree as ET

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
WP = "{http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing}"
WPS = "{http://schemas.microsoft.com/office/word/2010/wordprocessingShape}"
A = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
V = "{urn:schemas-microsoft-com:vml}"
XML_SPACE = "{http://www.w3.org/XML/1998/namespace}space"


def read_exam_info(exam_path):
    with zipfile.ZipFile(exam_path) as z:
        root = ET.fromstring(z.read("word/document.xml"))
    paras = [
        "".join(t.text or "" for t in p.iter(W + "t")).strip()
        for p in root.findall(f".//{W}body/{W}p")
    ]
    title = next((t for t in paras if t), "初中语文跨年级综合质量检测")
    q9 = "客 至 烹 清 泉 谈 旧 学 或 临 帖 数 行"
    for i, t in enumerate(paras):
        if "断句" in t and i + 1 < len(paras) and paras[i + 1]:
            q9 = paras[i + 1]
            break
    return title, q9


def isolate_drawing(host, label, x, y, w, h, indent=8, border=True, vertical=False):
    uid = 100 + 16 * host.getparent().index(host) + len(list(host.iter(WP + "docPr")))
    emu = lambda p: int(round(p * 12700))
    x, y, w, h = map(emu, (x, y, w, h))
    pad = emu(indent)
    line = (
        '<a:ln w="9525"><a:solidFill><a:srgbClr val="343940"/></a:solidFill></a:ln>'
        if border
        else "<a:ln><a:noFill/></a:ln>"
    )
    vert = ' vert="eaVert"' if vertical else ""
    run = ET.fromstring(f'''<w:r xmlns:w="{W[1:-1]}" xmlns:wp="{WP[1:-1]}" xmlns:a="{A[1:-1]}" xmlns:wps="{WPS[1:-1]}">
      <w:drawing><wp:anchor distT="0" distB="0" distL="0" distR="0" simplePos="0" relativeHeight="{uid}"
               behindDoc="0" locked="0" layoutInCell="1" allowOverlap="1">
        <wp:simplePos x="0" y="0"/>
        <wp:positionH relativeFrom="page"><wp:posOffset>{x}</wp:posOffset></wp:positionH>
        <wp:positionV relativeFrom="page"><wp:posOffset>{y}</wp:posOffset></wp:positionV>
        <wp:extent cx="{w}" cy="{h}"/><wp:effectExtent l="0" t="0" r="0" b="0"/><wp:wrapNone/>
        <wp:docPr id="{uid}" name="{label}"/><wp:cNvGraphicFramePr/>
        <a:graphic><a:graphicData uri="{WPS[1:-1]}"><wps:wsp>
          <wps:cNvSpPr txBox="1"/><wps:spPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="{w}" cy="{h}"/></a:xfrm>
          <a:prstGeom prst="rect"><a:avLst/></a:prstGeom><a:noFill/>{line}</wps:spPr>
          <wps:txbx><w:txbxContent/></wps:txbx>
          <wps:bodyPr{vert} lIns="{pad}" tIns="{pad}" rIns="{pad}" bIns="{pad}" anchor="t"><a:noAutofit/></wps:bodyPr>
        </wps:wsp></a:graphicData></a:graphic>
      </wp:anchor></w:drawing></w:r>''')
    host.append(run)
    return run.find(".//" + W + "txbxContent")


def add_box(host, label, x, y, w, h):
    return isolate_drawing(host, label, x, y, w, h)


def add_essay_grid(box, count):
    def mark(node, name, attrs):
        return ET.SubElement(node, W + name, {W + k: str(v) for k, v in attrs.items()})

    width, row_height = 450, 411
    table = mark(box, "tbl", {})
    pr = mark(table, "tblPr", {})
    mark(pr, "tblW", {"w": 22 * width, "type": "dxa"})
    mark(pr, "tblCellSpacing", {"w": 38, "type": "dxa"})
    borders = mark(pr, "tblBorders", {})
    for edge in ("top", "left", "bottom", "right", "insideH", "insideV"):
        mark(borders, edge, {"val": "single", "sz": 4, "color": "67747A"})
    mark(pr, "tblLayout", {"type": "fixed"})
    grid = mark(table, "tblGrid", {})
    for _ in range(22):
        mark(grid, "gridCol", {"w": width})
    for _ in range(count):
        row = mark(table, "tr", {})
        tr_pr = mark(row, "trPr", {})
        mark(tr_pr, "trHeight", {"val": row_height, "hRule": "exact"})
        for _ in range(22):
            cell = mark(row, "tc", {})
            props = mark(cell, "tcPr", {})
            mark(props, "tcW", {"w": width, "type": "dxa"})
            mark(cell, "p", {})
    fill_txbx(box, [""])


def make_table(box, rows, widths, height, merge_first=False):
    def node(parent, n, attrs):
        return ET.SubElement(parent, W + n, {W + k: str(v) for k, v in attrs.items()})

    table = node(box, "tbl", {})
    props = node(table, "tblPr", {})
    node(props, "tblW", {"type": "dxa", "w": sum(widths)})
    borders = node(props, "tblBorders", {})
    for edge in ("top", "left", "bottom", "right", "insideH", "insideV"):
        node(borders, edge, {"val": "single", "sz": 5, "color": "454D51"})
    node(props, "tblLayout", {"type": "fixed"})
    margin = node(props, "tblCellMar", {})
    for edge in ("left", "right", "top", "bottom"):
        node(margin, edge, {"type": "dxa", "w": 35})
    grid = node(table, "tblGrid", {})
    for width in widths:
        node(grid, "gridCol", {"w": width})
    for k, values in enumerate(rows):
        row = node(table, "tr", {})
        rpr = node(row, "trPr", {})
        node(rpr, "trHeight", {"val": height, "hRule": "exact"})
        merge = k == 0 and merge_first
        for width, value in (
            [(sum(widths), values[0])] if merge else zip(widths, values)
        ):
            cell = node(row, "tc", {})
            cpr = node(cell, "tcPr", {})
            node(cpr, "tcW", {"type": "dxa", "w": width})
            if merge:
                node(cpr, "gridSpan", {"val": len(widths)})
            node(cpr, "vAlign", {"val": "center"})
            fill_txbx(cell, [value], font_pt=9, line_twips=208)
            node(cell[-1].find(W + "pPr"), "jc", {"val": "center"})
    fill_txbx(box, [""], font_pt=4, line_twips=80)


def fill_txbx(box, lines, font_pt=11.0, line_twips=360):
    for entry in lines:
        text, bold = entry if isinstance(entry, tuple) else (entry, False)
        p = ET.SubElement(box, W + "p")
        pp = ET.SubElement(p, W + "pPr")
        ET.SubElement(
            pp,
            W + "spacing",
            {
                W + "before": "0",
                W + "after": "0",
                W + "line": str(line_twips),
                W + "lineRule": "exact",
            },
        )
        r = ET.SubElement(p, W + "r")
        rp = ET.SubElement(r, W + "rPr")
        ET.SubElement(
            rp,
            W + "rFonts",
            {
                W + "ascii": "Times New Roman",
                W + "hAnsi": "Times New Roman",
                W + "eastAsia": "宋体",
            },
        )
        if bold:
            ET.SubElement(rp, W + "b")
        ET.SubElement(rp, W + "sz", {W + "val": str(round(font_pt * 2))})
        t = ET.SubElement(r, W + "t", {XML_SPACE: "preserve"})
        t.text = text


def solve(in_dir="/workspace/input", out_dir="/workspace/output"):
    files = sorted(
        f for f in os.listdir(in_dir) if f.endswith(".docx") and not f.startswith("~")
    )
    template = next(f for f in files if "答题卡" in f)
    exam = next(f for f in files if f != template)
    title, q9_sent = read_exam_info(os.path.join(in_dir, exam))
    card_title = title + "答题卡"
    with zipfile.ZipFile(os.path.join(in_dir, template)) as z:
        package = {n: z.read(n) for n in z.namelist()}
    root = ET.fromstring(package["word/document.xml"])
    page = root.find(".//" + W + "body")
    # Retain the candidate information, number grids and second side of the supplied card.
    host = page[0]
    reverse = page[48]
    for item in list(page)[:47]:
        for shape in list(item.findall(".//" + V + "textbox")):
            text = "".join(t.text or "" for t in shape.iter(W + "t"))
            if "缺考" not in text:
                pict = shape.getparent().getparent()
                if pict.tag == W + "pict":
                    pict.getparent().remove(pict)
    for item in list(page)[:6]:
        for run in list(item.findall(W + "r")):
            if run.find(W + "t") is not None:
                item.remove(run)
        if item.tag == W + "tbl":
            page.remove(item)
    for item in list(page)[:47]:
        for pict in list(item.findall(".//" + W + "pict")):
            if pict.find(".//" + V + "textbox") is not None:
                pict.getparent().remove(pict)
    heading = ET.Element(W + "txbxContent")
    fill_txbx(heading, [(card_title, True)], font_pt=17, line_twips=515)
    first_line = heading[0]
    ET.SubElement(first_line.find(W + "pPr"), W + "ind", {W + "left": "670"})
    page.insert(0, first_line)
    info = isolate_drawing(host, "Candidate information", 69, 96, 175, 92, 5, False)
    fill_txbx(info, [("考生信息", True)], font_pt=11)
    make_table(info, [("姓名", ""), ("学号", "")], [780, 1980], 515)
    notice = isolate_drawing(
        host, "Instructions and absence marking", 69, 179, 232, 75, 5, False
    )
    fill_txbx(
        notice,
        ["正确填涂示例：■　请使用 2B 铅笔。", "缺考标记：[　]（由监考员填涂）"],
        font_pt=11,
    )
    number = isolate_drawing(host, "Candidate number", 335, 90, 242, 165, 3, False)
    labels = (
        [("考号填涂区",) + ("",) * 7]
        + [("",) * 8]
        + [tuple("[" + str(v) + "]" for _ in range(8)) for v in range(10)]
    )
    make_table(number, labels, [555] * 8, 256, merge_first=True)
    choice = add_box(host, "Choices", 69, 265, 518, 34)
    left_top = add_box(host, "Language skills", 69, 307, 518, 262)
    left_bottom = add_box(host, "Classical reading", 69, 578, 518, 193)
    right_boxes = [
        add_box(host, "Reading and translation", 609, 45, 516, 254),
        add_box(host, "Media and language", 609, 308, 516, 294),
        add_box(host, "Literature reading", 609, 611, 516, 159),
    ]

    ul = "_" * 68
    fill_txbx(
        choice,
        [
            "选择题   3 [A][B][C][D]   4 [A][B][C][D]   7 [A][B][C][D]   12 [A][B][C][D]   19 [A][B][C][D]"
        ],
        font_pt=10.5,
        line_twips=280,
    )
    fill_txbx(
        left_top,
        [
            ("一、积累运用（21分）", True),
            f"1.（10分）①{'_' * 25}  ②{'_' * 25}",
            f"          ③{'_' * 25}  ④{'_' * 25}",
            f"          ⑤{'_' * 25}  ⑥{'_' * 25}",
            f"          ⑦{'_' * 25}  ⑧{'_' * 25}",
            f"          ⑨{'_' * 25}  ⑩{'_' * 25}",
            f"2.（3分）（1）{'_' * 13}  （2）{'_' * 13}  （3）{'_' * 13}",
            f"5.（2分）我选（    ）  理由：{'_' * 38}",
            ul,
            f"6.（2分）上联：{'_' * 24}（下联：一湾新月照书声）",
        ],
    )
    fill_txbx(
        left_bottom,
        [
            ("二、阅读（49分）  （一）（19分）", True),
            f"8.（6分）（1）{'_' * 52}",
            ul,
            f"（2）{'_' * 60}",
            ul,
            f"9.（3分）{q9_sent}",
        ],
    )
    fill_txbx(
        right_boxes[0],
        [
            f"10.（4分）{'_' * 56}",
            ul,
            ul,
            f"11.（4分）{'_' * 56}",
            ul,
            ul,
            ("（二）（10分）", True),
            f"13.（3分）我选（    ）  分析：{'_' * 37}",
            ul,
            ul,
            f"14.（4分）例1：{'_' * 51}",
            ul,
            f"例2：{'_' * 60}",
            ul,
        ],
    )
    fill_txbx(
        right_boxes[1],
        [
            ("（三）（14分）", True),
            f"15.（2分）（1）{'_' * 22}  （2）{'_' * 22}",
            f"16.（4分）我选（    ）  理由：{'_' * 37}",
            ul,
            ul,
            f"17.（3分）{'_' * 56}",
            ul,
            ul,
            f"18.（5分）{'_' * 56}",
            ul,
            ul,
            ul,
            ul,
        ],
    )
    fill_txbx(
        right_boxes[2], [("（四）（6分）", True), f"20.（4分）{'_' * 56}", ul, ul, ul]
    )

    for outer in list(page)[page.index(reverse) :]:
        for pict in list(outer.findall(".//" + W + "pict")):
            if pict.find(".//" + V + "textbox") is not None:
                pict.getparent().remove(pict)
    essay = isolate_drawing(reverse, "Composition", 606, 41, 550, 744, 5)
    fill_txbx(
        essay,
        [
            ("三、作文  21.（50分）", True),
            "题目：_____________________________________________",
        ],
        font_pt=13,
    )
    add_essay_grid(essay, 32)
    fill_txbx(essay, ["600"], font_pt=8, line_twips=180)
    continued = isolate_drawing(
        reverse, "Composition continuation", 45, 41, 550, 365, 5
    )
    fill_txbx(continued, [("作文续写", True)], font_pt=12)
    add_essay_grid(continued, 8)
    fill_txbx(continued, ["800"], font_pt=8, line_twips=180)
    seal = isolate_drawing(reverse, "Binding edge", 1162, 53, 18, 689, 1, False, True)
    fill_txbx(
        seal,
        ["············ 密 ············ 封 ············ 线 ············"],
        font_pt=10,
    )
    os.makedirs(out_dir, exist_ok=True)
    package["word/document.xml"] = ET.tostring(
        root, encoding="UTF-8", xml_declaration=True
    )
    with zipfile.ZipFile(
        os.path.join(out_dir, card_title + ".docx"), "w", zipfile.ZIP_DEFLATED
    ) as z:
        for name, contents in package.items():
            z.writestr(name, contents)


if __name__ == "__main__":
    solve(*sys.argv[1:3])
