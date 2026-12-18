"""Rebuild the editable route diagram, removing the fourth row and reconnecting its neighbors."""

import os
import sys
from xml.sax.saxutils import escape
from docx import Document
from docx.oxml import parse_xml
from docx.shared import Pt

W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
PIC_NS = "http://schemas.openxmlformats.org/drawingml/2006/picture"
V_NS = "urn:schemas-microsoft-com:vml"
DECLS = (
    'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" '
    'xmlns:wp="http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing" '
    'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
    'xmlns:wps="http://schemas.microsoft.com/office/word/2010/wordprocessingShape"'
)


def _emu(pt):
    return int(round(pt * 12700))


def build_flowchart(in_path, out_path):
    doc = Document(in_path)
    sec = doc.sections[0]
    if (not sec.page_width or not sec.page_height
            or abs(sec.page_width.pt - 595.3) > 8.0
            or abs(sec.page_height.pt - 841.9) > 8.0):
        sec.page_width, sec.page_height = Pt(595.3), Pt(841.9)
    pw, ph = sec.page_width.pt, sec.page_height.pt
    lm = sec.left_margin.pt if sec.left_margin is not None else 90.0
    rm = sec.right_margin.pt if sec.right_margin is not None else 90.0
    tm = sec.top_margin.pt if sec.top_margin is not None else 51.0
    bm = sec.bottom_margin.pt if sec.bottom_margin is not None else 51.0
    if ph - tm - bm < 590.0 or tm + 606.0 > ph - 10.0:
        sec.top_margin = sec.bottom_margin = Pt(51.0)
        tm = bm = 51.0
    if pw - lm - rm < 390.0:
        sec.left_margin = sec.right_margin = Pt(90.0)
        lm = rm = 90.0

    body = doc.element.body
    for p in body.findall(f"{{{W_NS}}}p"):
        for child in list(p):
            if child.findall(f".//{{{PIC_NS}}}pic") or child.findall(f".//{{{V_NS}}}imagedata"):
                p.remove(child)

    p0 = doc.paragraphs[0] if doc.paragraphs else doc.add_paragraph()
    p0_el = p0._p
    for child in list(p0_el):
        p0_el.remove(child)
    p0_el.append(parse_xml(
        f'<w:pPr xmlns:w="{W_NS}"><w:snapToGrid w:val="0"/>'
        f'<w:spacing w:before="0" w:after="0" w:line="240" w:lineRule="auto"/>'
        f'<w:jc w:val="center"/></w:pPr>'
    ))
    p0_el.append(parse_xml(
        f'<w:r xmlns:w="{W_NS}"><w:rPr>'
        f'<w:rFonts w:ascii="微软雅黑" w:hAnsi="微软雅黑" w:eastAsia="微软雅黑"/>'
        f'<w:b/><w:color w:val="1F1F1F"/><w:sz w:val="44"/><w:szCs w:val="44"/>'
        f'</w:rPr><w:t>技术路线图</w:t></w:r>'
    ))

    uid = [100]

    def add_box(x, y, w, h, text, geom="rect", font_pt=9.0, fill="FFFFFF",
                stroke="333333", insets=(3.6, 2.0, 3.6, 2.0), bold=False):
        uid[0] += 1
        i = uid[0]
        cx, cy = max(_emu(w), 360), max(_emu(h), 360)
        li, ti, ri, bi = (_emu(v) for v in insets)
        sz = int(round(font_pt * 2))
        av = '<a:gd name="adj" fmla="val 20000"/>' if geom == "roundRect" else ""
        ln = (f'<a:ln w="{_emu(0.75)}"><a:solidFill><a:srgbClr val="{stroke}"/></a:solidFill></a:ln>'
              if stroke else "<a:ln><a:noFill/></a:ln>")
        b_tag = "<w:b/>" if bold else ""
        p0_el.append(parse_xml(
            f'<w:r {DECLS}><w:drawing><wp:anchor distT="0" distB="0" distL="0" distR="0" '
            f'simplePos="0" relativeHeight="{251660000 + i}" behindDoc="0" locked="0" '
            f'layoutInCell="1" allowOverlap="1"><wp:simplePos x="0" y="0"/>'
            f'<wp:positionH relativeFrom="page"><wp:posOffset>{_emu(x)}</wp:posOffset></wp:positionH>'
            f'<wp:positionV relativeFrom="page"><wp:posOffset>{_emu(y)}</wp:posOffset></wp:positionV>'
            f'<wp:extent cx="{cx}" cy="{cy}"/>'
            f'<wp:effectExtent l="12700" t="12700" r="12700" b="12700"/><wp:wrapNone/>'
            f'<wp:docPr id="{i}" name="Node {i}"/><wp:cNvGraphicFramePr/>'
            f'<a:graphic><a:graphicData uri="http://schemas.microsoft.com/office/word/2010/wordprocessingShape">'
            f'<wps:wsp><wps:cNvSpPr/><wps:spPr>'
            f'<a:xfrm><a:off x="0" y="0"/><a:ext cx="{cx}" cy="{cy}"/></a:xfrm>'
            f'<a:prstGeom prst="{geom}"><a:avLst>{av}</a:avLst></a:prstGeom>'
            f'<a:solidFill><a:srgbClr val="{fill}"/></a:solidFill>{ln}</wps:spPr>'
            f'<wps:txbx><w:txbxContent><w:p><w:pPr><w:snapToGrid w:val="0"/>'
            f'<w:spacing w:before="0" w:after="0" w:line="230" w:lineRule="auto"/>'
            f'<w:jc w:val="center"/></w:pPr><w:r><w:rPr>'
            f'<w:rFonts w:ascii="微软雅黑" w:hAnsi="微软雅黑" w:eastAsia="微软雅黑"/>{b_tag}'
            f'<w:color w:val="1F1F1F"/><w:sz w:val="{sz}"/><w:szCs w:val="{sz}"/>'
            f'</w:rPr><w:t>{escape(text)}</w:t></w:r></w:p></w:txbxContent></wps:txbx>'
            f'<wps:bodyPr rot="0" vert="horz" wrap="square" lIns="{li}" tIns="{ti}" '
            f'rIns="{ri}" bIns="{bi}" anchor="ctr" anchorCtr="0"><a:noAutofit/></wps:bodyPr>'
            f'</wps:wsp></a:graphicData></a:graphic></wp:anchor></w:drawing></w:r>'
        ))

    def add_line(x1, y1, x2, y2, arrow=None, color="548235", line_pt=1.0):
        uid[0] += 1
        i = uid[0]
        lx, ty = min(x1, x2), min(y1, y2)
        cx, cy = max(_emu(abs(x2 - x1)), 360), max(_emu(abs(y2 - y1)), 360)
        end = (f'<a:{arrow}End type="triangle" w="med" len="med"/>' if arrow else "")
        p0_el.append(parse_xml(
            f'<w:r {DECLS}><w:drawing><wp:anchor distT="0" distB="0" distL="0" distR="0" '
            f'simplePos="0" relativeHeight="{251650000 + i}" behindDoc="0" locked="0" '
            f'layoutInCell="1" allowOverlap="1"><wp:simplePos x="0" y="0"/>'
            f'<wp:positionH relativeFrom="page"><wp:posOffset>{_emu(lx)}</wp:posOffset></wp:positionH>'
            f'<wp:positionV relativeFrom="page"><wp:posOffset>{_emu(ty)}</wp:posOffset></wp:positionV>'
            f'<wp:extent cx="{cx}" cy="{cy}"/>'
            f'<wp:effectExtent l="25400" t="25400" r="25400" b="25400"/><wp:wrapNone/>'
            f'<wp:docPr id="{i}" name="Conn {i}"/><wp:cNvGraphicFramePr/>'
            f'<a:graphic><a:graphicData uri="http://schemas.microsoft.com/office/word/2010/wordprocessingShape">'
            f'<wps:wsp><wps:cNvCnPr/><wps:spPr>'
            f'<a:xfrm><a:off x="0" y="0"/><a:ext cx="{cx}" cy="{cy}"/></a:xfrm>'
            f'<a:prstGeom prst="line"><a:avLst/></a:prstGeom><a:noFill/>'
            f'<a:ln w="{_emu(line_pt)}"><a:solidFill><a:srgbClr val="{color}"/></a:solidFill>{end}</a:ln>'
            f'</wps:spPr><wps:bodyPr/></wps:wsp></a:graphicData></a:graphic></wp:anchor></w:drawing></w:r>'
        ))

    def fork_down(parent_cx, y_top, y_mid, child_cxs, y_bot):
        add_line(parent_cx, y_top, parent_cx, y_mid)
        add_line(min(child_cxs), y_mid, max(child_cxs), y_mid)
        for cx in child_cxs:
            add_line(cx, y_mid, cx, y_bot, arrow="tail")

    def merge_down(child_cxs, y_top, y_mid, dst_cx, y_bot):
        for cx in child_cxs:
            add_line(cx, y_top, cx, y_mid)
        add_line(min(child_cxs), y_mid, max(child_cxs), y_mid)
        add_line(dst_cx, y_mid, dst_cx, y_bot, arrow="tail")

    body_cx = lm + (pw - lm - rm) / 2.0
    tcx = body_cx + 12.0
    y0 = tm + 34.0

    # Title horizontal divider
    add_line(body_cx - 192.0, y0, body_cx + 192.0, y0, color="333333", line_pt=1.0)

    # Left stage rounded labels
    for lbl, sy, sh in [("导入", y0 + 12, 72), ("核验", y0 + 108, 80),
                        ("研判", y0 + 210, 230), ("形成", y0 + 460, 112)]:
        add_box(tcx - 204, sy, 24, sh, lbl, geom="roundRect", font_pt=10.0,
                fill="E6E6E6", stroke="666666", insets=(5.0, 3.0, 5.0, 3.0), bold=True)

    # Layer 1 -> Layer 2 -> Layer 3
    add_box(tcx - 78, y0 + 12, 156, 24, "研究导入：明确目标与范围", font_pt=9.5)
    r2_cxs = [tcx - 129, tcx - 43, tcx + 43, tcx + 129]
    r2_lbls = ["政策信息梳理", "资料归集校核", "参考案例对照", "业务流程梳理"]
    fork_down(tcx, y0 + 36, y0 + 48, r2_cxs, y0 + 60)
    for cx, lbl in zip(r2_cxs, r2_lbls):
        add_box(cx - 37, y0 + 60, 74, 24, lbl, font_pt=9.0)
    merge_down(r2_cxs, y0 + 84, y0 + 96, tcx, y0 + 108)
    add_box(tcx - 78, y0 + 108, 156, 24, "需求要点识别与目标分解", font_pt=9.5)

    # Direct connection (deleted old row 4) to Feasibility decision + feedback loop
    add_line(tcx, y0 + 132, tcx, y0 + 152, arrow="tail")
    add_box(tcx - 52, y0 + 152, 104, 36, "可行性确认", geom="flowChartDecision",
            font_pt=9.0, insets=(2.0, 1.0, 2.0, 1.0))
    add_box(tcx + 90, y0 + 158, 76, 24, "完善资料与方案", font_pt=9.0)
    add_line(tcx + 52, y0 + 170, tcx + 90, y0 + 170, arrow="tail")
    add_line(tcx + 166, y0 + 170, tcx + 180, y0 + 170)
    add_line(tcx + 180, y0 + 72, tcx + 180, y0 + 170)
    add_line(tcx + 166, y0 + 72, tcx + 180, y0 + 72, arrow="head")
    add_box(tcx + 56, y0 + 154, 30, 13, "不通过", font_pt=8.5, stroke=None, insets=(1.0, 0.5, 1.0, 0.5))
    add_box(tcx + 6, y0 + 191, 24, 13, "通过", font_pt=8.5, stroke=None, insets=(1.0, 0.5, 1.0, 0.5))

    # Layer 5 -> Layer 6 -> Layer 7 (7 narrow vertical boxes) -> Layer 8
    add_line(tcx, y0 + 188, tcx, y0 + 210, arrow="tail")
    add_box(tcx - 68, y0 + 210, 136, 24, "运行环境综合研判", font_pt=9.5)
    ocx, icx = tcx - 102, tcx + 102
    fork_down(tcx, y0 + 234, y0 + 246, [ocx, icx], y0 + 258)
    add_box(ocx - 41, y0 + 258, 82, 24, "外部条件研判", font_pt=9.0)
    add_box(icx - 41, y0 + 258, 82, 24, "内部能力评阅", font_pt=9.0)

    n_out = [tcx - 134, tcx - 102, tcx - 70]
    n_in = [tcx + 57, tcx + 87, tcx + 117, tcx + 147]
    fork_down(ocx, y0 + 282, y0 + 294, n_out, y0 + 306)
    fork_down(icx, y0 + 282, y0 + 294, n_in, y0 + 306)
    for cx, lbl in zip(n_out, ["政策环境扫描", "需求场景识别", "协同网络分析"]):
        add_box(cx - 11, y0 + 306, 22, 86, lbl, font_pt=9.0, insets=(4.0, 3.0, 4.0, 3.0))
    for cx, lbl in zip(n_in, ["资源储备评估", "流程执行能力", "技术支撑能力", "运营协调机制"]):
        add_box(cx - 11, y0 + 306, 22, 86, lbl, font_pt=9.0, insets=(4.0, 3.0, 4.0, 3.0))

    merge_down(n_out, y0 + 392, y0 + 404, ocx, y0 + 416)
    merge_down(n_in, y0 + 392, y0 + 404, icx, y0 + 416)
    add_box(ocx - 41, y0 + 416, 82, 24, "EFE评阅清单", font_pt=9.0)
    add_box(tcx - 41, y0 + 416, 82, 24, "适配矩阵", font_pt=9.0)
    add_box(icx - 41, y0 + 416, 82, 24, "IFE评阅清单", font_pt=9.0)
    add_line(ocx + 41, y0 + 428, tcx - 41, y0 + 428, arrow="tail")
    add_line(tcx + 41, y0 + 428, icx - 41, y0 + 428, arrow="head")

    # Layers 9 -> 10 -> 11
    for prev_y2, ny, nw, lbl in [
        (y0 + 440, y0 + 460, 156, "实施路径定位与方案设计"),
        (y0 + 484, y0 + 504, 156, "组织保障与质量闭环"),
        (y0 + 528, y0 + 548, 120, "归纳与展望"),
    ]:
        add_line(tcx, prev_y2, tcx, ny, arrow="tail")
        add_box(tcx - nw / 2.0, ny, nw, 24, lbl, font_pt=9.5)

    add_box(tcx - 185, ny + 37, 370, 16, "注：图中机构、业务数据与流程节点均为虚构化编制，未包含真实联系方式或金额。", font_pt=8.0, fill="FFFFFF", stroke=None, insets=(0, 0, 0, 0))
    doc.save(out_path)


def main():
    in_arg = sys.argv[1] if len(sys.argv) > 1 else "/workspace/input"
    out_arg = sys.argv[2] if len(sys.argv) > 2 else "/workspace/output"
    in_path = in_arg if in_arg.lower().endswith(".docx") else os.path.join(in_arg, "技术路线图.docx")
    if out_arg.lower().endswith(".docx"):
        out_path = out_arg
        os.makedirs(os.path.dirname(out_path) or ".", exist_ok=True)
    else:
        os.makedirs(out_arg, exist_ok=True)
        out_path = os.path.join(out_arg, "技术路线图.docx")
    build_flowchart(in_path, out_path)


if __name__ == "__main__":
    main()
