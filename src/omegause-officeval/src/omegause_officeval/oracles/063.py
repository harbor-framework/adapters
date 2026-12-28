"""Edit the operations review and chart the five monthly revenue and profitability figures."""

import copy
import os
import re
import sys

from lxml import etree
from pptx import Presentation
from pptx.chart.data import CategoryChartData
from pptx.dml.color import RGBColor
from pptx.enum.chart import XL_CHART_TYPE, XL_LEGEND_POSITION
from pptx.oxml.ns import qn
from pptx.util import Cm, Pt

A_NS = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
C_NS = "{http://schemas.openxmlformats.org/drawingml/2006/chart}"
R_NS = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"


def _norm(text: str) -> str:
    return re.sub(r"\s+", "", text or "")


def _find_slide(prs, key: str):
    for slide in prs.slides:
        txt = "".join(s.text_frame.text for s in slide.shapes if s.has_text_frame)
        if key in _norm(txt):
            return slide
    raise ValueError(f"Slide not found: {key}")


def _find_shape(slide, text: str, exact: bool = True):
    target = _norm(text)
    for s in slide.shapes:
        if not s.has_text_frame:
            continue
        cur = _norm(s.text_frame.text)
        if (cur == target) if exact else (target in cur):
            return s
    return None


def _style_run(run, pt: float, hex_rgb: str, bold=None) -> None:
    run.font.size = Pt(pt)
    if bold is not None:
        run.font.bold = bold
    run.font.color.rgb = RGBColor.from_string(hex_rgb)
    run.font.name = "Microsoft YaHei"
    r_pr = run._r.get_or_add_rPr()
    ea = r_pr.find(A_NS + "ea")
    if ea is None:
        ea = etree.Element(A_NS + "ea")
        latin = r_pr.find(A_NS + "latin")
        if latin is not None:
            latin.addnext(ea)
        else:
            r_pr.append(ea)
    ea.set("typeface", "Microsoft YaHei")


def solve(in_dir: str = "/workspace/input", out_dir: str = "/workspace/output") -> str:
    in_pptx = (
        in_dir
        if os.path.isfile(in_dir)
        else os.path.join(
            in_dir,
            sorted(
                f
                for f in os.listdir(in_dir)
                if f.lower().endswith(".pptx") and not f.startswith("~$")
            )[0],
        )
    )
    out_pptx = (
        out_dir
        if out_dir.lower().endswith(".pptx")
        else os.path.join(out_dir, os.path.basename(in_pptx))
    )
    os.makedirs(os.path.dirname(os.path.abspath(out_pptx)), exist_ok=True)
    prs = Presentation(in_pptx)

    # Task 2: Slide 2 (岗位职责) — add "排班岗" title to 3rd card
    s2 = _find_slide(prs, "岗位职责")
    if _find_shape(s2, "排班岗") is None:
        cards = sorted(
            [
                s
                for s in s2.shapes
                if abs(s.width - 2971800) < 100000 and abs(s.height - 3977640) < 100000
            ],
            key=lambda s: s.left,
        )
        t1, t2 = _find_shape(s2, "主播执行"), _find_shape(s2, "互动场控")
        left = (
            cards[2].left + ((t1.left - cards[0].left) + (t2.left - cards[1].left)) // 2
        )
        tb = s2.shapes.add_textbox(left, (t1.top + t2.top) // 2, t1.width, t1.height)
        tb.fill.background()
        src_bp, dst_bp = (
            t1.text_frame._txBody.find(A_NS + "bodyPr"),
            tb.text_frame._txBody.find(A_NS + "bodyPr"),
        )
        if src_bp is not None and dst_bp is not None:
            new_bp = copy.deepcopy(src_bp)
            new_bp.set("wrap", "none")
            tb.text_frame._txBody.replace(dst_bp, new_bp)
        p = tb.text_frame.paragraphs[0]
        src_ppr = t1.text_frame.paragraphs[0]._p.find(A_NS + "pPr")
        if src_ppr is not None:
            p._p.insert(0, copy.deepcopy(src_ppr))
        run = p.add_run()
        run.text = "排班岗"
        _style_run(run, 24, "0F5963", bold=True)

    # Task 3a: Slide 5 (工作成效) — zero rotations and set pure #F3FAFB background
    s5 = _find_slide(prs, "工作成效")
    for xfrm in s5._element.findall(".//" + A_NS + "xfrm"):
        xfrm.attrib.pop("rot", None)
    old_bg = s5._element.find(f"{qn('p:cSld')}/{qn('p:bg')}")
    bg_rids = [
        b.get(R_NS + "embed")
        for b in (old_bg.findall(".//" + A_NS + "blip") if old_bg is not None else [])
        if b.get(R_NS + "embed")
    ]
    s5.background.fill.solid()
    s5.background.fill.fore_color.rgb = RGBColor(0xF3, 0xFA, 0xFB)
    for rid in bg_rids:
        if rid not in s5._element.xml:
            s5.part.drop_rel(rid)

    # Task 3b: Slide 6 (问题复盘) — deduplicate bullet in "优化动作"
    s6 = _find_slide(prs, "问题复盘")
    opt_body = _find_shape(s6, "建立开播前话术检查表", exact=False)
    seen = set()
    for p in list(opt_body.text_frame.paragraphs):
        key = _norm(p.text).lstrip("•·")
        if not key or key in seen:
            p._p.getparent().remove(p._p)
        else:
            seen.add(key)
            p.line_spacing = 2.0
            for r in p.runs:
                _style_run(r, 16, "203942")

    # Task 4: Slide 9 (后续规划) — delete Mid-term card & bottom slogan, update Long-term body
    s9 = _find_slide(prs, "后续规划")
    p_cards = sorted(
        [
            s
            for s in s9.shapes
            if abs(s.width - 3063240) < 100000 and abs(s.height - 2331720) < 100000
        ],
        key=lambda s: s.left,
    )
    for victim in (
        p_cards[1],
        _find_shape(s9, "中期"),
        _find_shape(s9, "沉淀品类知识库", False),
        _find_shape(s9, "稳住基本盘", False),
    ):
        if victim is not None:
            victim._element.getparent().remove(victim._element)
    near_t, near_b = _find_shape(s9, "近期"), _find_shape(s9, "完善话术卡片", False)
    long_t, long_b = (
        _find_shape(s9, "长期"),
        _find_shape(s9, "形成可复用复盘模板", False),
    )
    for grp, target_x in (
        ((p_cards[0], near_t, near_b), 2346960),
        ((p_cards[2], long_t, long_b), 6781800),
    ):
        dx = target_x - grp[0].left
        for sh in grp:
            sh.left += dx
    for p in [p for p in list(long_b.text_frame.paragraphs) if not _norm(p.text)]:
        p._p.getparent().remove(p._p)
    for p, line in zip(
        long_b.text_frame.paragraphs,
        ("搭建标准化复盘范式", "强化岗位协同配合效能", "赋能团队稳步长效发展"),
    ):
        for extra_r in list(p.runs)[1:]:
            p._p.remove(extra_r._r)
        r0 = p.runs[0] if p.runs else p.add_run()
        r0.text = line
        p.line_spacing = 1.5
        _style_run(r0, 16, "203942")

    # Task 1: Slide 10 (感谢聆听) — insert native dual-axis smooth line chart
    s10 = _find_slide(prs, "感谢聆听")
    cd = CategoryChartData()
    cd.categories = ["1月", "2月", "3月", "4月", "5月"]
    cd.add_series("营收数值", [68000, 352000, 486000, 423000, 579000])
    cd.add_series("盈利比值", [1.42, 1.56, 1.71, 1.63, 1.85])
    chart = s10.shapes.add_chart(
        XL_CHART_TYPE.LINE_MARKERS, Cm(18.3), Cm(4.2), Cm(14.6), Cm(10.6), cd
    ).chart
    chart.has_title = False
    chart.has_legend = True
    chart.legend.position = XL_LEGEND_POSITION.TOP
    chart.legend.include_in_layout = False
    chart.font.name = "Microsoft YaHei"
    chart.font.size = Pt(10)
    def_rpr = chart._chartSpace.find(".//" + A_NS + "defRPr")
    if def_rpr is not None:
        def_rpr.append(etree.Element(A_NS + "ea", typeface="Microsoft YaHei"))
    for ser_obj, clr in zip(chart.series, ("29A7A5", "E07A3A")):
        ser_obj.smooth = True
        ser_obj.format.line.color.rgb = RGBColor.from_string(clr)
        ser_obj.format.line.width = Pt(2.25)

    plot = chart._chartSpace.find(f"{C_NS}chart/{C_NS}plotArea")
    lc1, cat1, val1 = (
        plot.find(C_NS + "lineChart"),
        plot.find(C_NS + "catAx"),
        plot.find(C_NS + "valAx"),
    )
    for ser_el in lc1.findall(C_NS + "ser"):
        (
            ser_el.find(C_NS + "smooth")
            if ser_el.find(C_NS + "smooth") is not None
            else etree.SubElement(ser_el, C_NS + "smooth")
        ).set("val", "1")
    lc2, cat2, val2 = copy.deepcopy(lc1), copy.deepcopy(cat1), copy.deepcopy(val1)
    lc1.remove(lc1.findall(C_NS + "ser")[1])
    lc2.remove(lc2.findall(C_NS + "ser")[0])
    sec_cat_id, sec_val_id = "209473501", "209473502"
    lc2.findall(C_NS + "axId")[0].set("val", sec_cat_id)
    lc2.findall(C_NS + "axId")[1].set("val", sec_val_id)
    lc1.addnext(lc2)
    cat2.find(C_NS + "axId").set("val", sec_cat_id)
    (
        cat2.find(C_NS + "delete")
        if cat2.find(C_NS + "delete") is not None
        else etree.SubElement(cat2, C_NS + "delete")
    ).set("val", "1")
    cat2.find(C_NS + "axPos").set("val", "t")
    cat2.find(C_NS + "crossAx").set("val", sec_val_id)
    cat2.find(C_NS + "crosses").set("val", "max")
    val2.find(C_NS + "axId").set("val", sec_val_id)
    val2.find(C_NS + "axPos").set("val", "r")
    val2.find(C_NS + "crossAx").set("val", sec_cat_id)
    val2.find(C_NS + "crosses").set("val", "max")
    for axis, side in ((val1, "low"), (val2, "high")):
        tick = axis.find(C_NS + "tickLblPos")
        if tick is not None:
            tick.set("val", side)
    if val2.find(C_NS + "majorGridlines") is not None:
        val2.remove(val2.find(C_NS + "majorGridlines"))
    val1.addnext(cat2)
    cat2.addnext(val2)
    sp_pr = etree.Element(C_NS + "spPr")
    etree.SubElement(
        etree.SubElement(sp_pr, A_NS + "solidFill"), A_NS + "srgbClr", val="F9FEFE"
    )
    etree.SubElement(
        etree.SubElement(
            etree.SubElement(sp_pr, A_NS + "ln", w="12700"), A_NS + "solidFill"
        ),
        A_NS + "srgbClr",
        val="B9E1E4",
    )
    chart._chartSpace.find(C_NS + "chart").addnext(sp_pr)
    etree.cleanup_namespaces(chart._chartSpace)

    prs.save(out_pptx)
    os.chmod(out_pptx, 0o644)
    return out_pptx


if __name__ == "__main__":
    solve(*(sys.argv[1:3]))
