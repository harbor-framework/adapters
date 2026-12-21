#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Deterministic reference solver for OfficeVal Task 041.

Template ambiguities documented from the public materials:
1. 对比分析表.xlsx in the preview lists values in D2 ('单线产能') and D4 ('维护空间') under
   '方案C：智能柔性产线', whereas the slide-19 trial-run specification requires those two
   cells to remain blank while copying the other 22 cells from the workbook.
2. Exact placement/border shade of the three 1448x1086 PNGs on '风险机制', exact entrance
   preset on '可行性论证', and exact wording of the >=50-char / 5-item expansions on
   '目标设定', '模拟试验一', and '总体方案' are open-ended within layout/format constraints;
   on '模拟试验一' the '验证结论' body box (originally 8.76x1.40cm) is enlarged to >=9x2cm,
   and on '整体试运行' the monitoring photo is shifted right of the 24.07x10.59cm table.
"""

import os
import re
import sys
import openpyxl
from lxml import etree
from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.util import Cm, Pt

P_NS = "http://schemas.openxmlformats.org/presentationml/2006/main"
A = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
P = "{%s}" % P_NS


def norm(text):
    return re.sub(r"[\s\xa0\u200b]+", "", text or "")


def iter_shapes(container):
    for shp in container.shapes:
        yield shp
        if shp.shape_type == 6:
            yield from iter_shapes(shp)


def pictures(slide):
    return [
        s
        for s in iter_shapes(slide)
        if s.element.tag == P + "pic"
        and s.element.find(".//" + A + "videoFile") is None
    ]


def style_run(run, family=None, size=None, bold=None, rgb=None):
    if size is not None:
        run.font.size = Pt(size)
    if bold is not None:
        run.font.bold = bold
    if rgb is not None:
        run.font.color.rgb = RGBColor.from_string(rgb)
    if family is not None:
        run.font.name = family
        rpr = run._r.get_or_add_rPr()
        latin = rpr.find(A + "latin")
        for tag in ("cs", "ea"):
            el = rpr.find(A + tag)
            if el is None:
                el = etree.Element(A + tag)
                latin.addnext(el) if latin is not None else rpr.append(el)
            el.set("typeface", family)


def style_tf(tf, **kw):
    for para in tf.paragraphs:
        if para.text.strip() and not para.runs:
            para.text = para.text.strip()
        for run in para.runs:
            style_run(run, **kw)


def set_tf_text(tf, text, **kw):
    paras = list(tf.paragraphs)
    for extra_p in paras[1:]:
        extra_p._p.getparent().remove(extra_p._p)
    runs = list(paras[0].runs)
    for extra_r in runs[1:]:
        extra_r._r.getparent().remove(extra_r._r)
    r0 = runs[0] if runs else paras[0].add_run()
    r0.text = text
    style_run(r0, **kw)


def find_text_shape(slide, key, exact=False):
    for shp in iter_shapes(slide):
        if (
            getattr(shp, "has_text_frame", False)
            and shp.has_text_frame
            and shp.text_frame.text.strip()
        ):
            txt = norm(shp.text_frame.text)
            if (txt == norm(key)) if exact else (norm(key) in txt):
                return shp
    return None


def find_slide(prs, key):
    for sld in prs.slides:
        if find_text_shape(sld, key, exact=True) is not None:
            return sld
    for sld in prs.slides:
        if find_text_shape(sld, key, exact=False) is not None:
            return sld
    raise KeyError(key)


def put_timing(slide, timing_el):
    old = slide.element.find(P + "timing")
    if old is not None:
        slide.element.replace(old, timing_el)
    else:
        ext = slide.element.find(P + "extLst")
        ext.addprevious(timing_el) if ext is not None else slide.element.append(
            timing_el
        )


def set_entrance_anim(slide, spid, preset_id, subtype, flt):
    put_timing(
        slide,
        etree.fromstring(
            f'<p:timing xmlns:p="{P_NS}"><p:tnLst><p:par><p:cTn id="1" dur="indefinite" restart="never" nodeType="tmRoot"><p:childTnLst>'
            f'<p:seq concurrent="1" nextAc="seek"><p:cTn id="2" dur="indefinite" nodeType="mainSeq"><p:childTnLst>'
            f'<p:par><p:cTn id="3" fill="hold"><p:stCondLst><p:cond delay="indefinite"/></p:stCondLst><p:childTnLst>'
            f'<p:par><p:cTn id="4" fill="hold"><p:stCondLst><p:cond delay="0"/></p:stCondLst><p:childTnLst>'
            f'<p:par><p:cTn id="5" presetID="{preset_id}" presetClass="entr" presetSubtype="{subtype}" fill="hold" nodeType="clickEffect">'
            f'<p:stCondLst><p:cond delay="0"/></p:stCondLst><p:childTnLst>'
            f'<p:set><p:cBhvr><p:cTn id="6" dur="1" fill="hold"><p:stCondLst><p:cond delay="0"/></p:stCondLst></p:cTn>'
            f'<p:tgtEl><p:spTgt spid="{spid}"/></p:tgtEl><p:attrNameLst><p:attrName>style.visibility</p:attrName></p:attrNameLst></p:cBhvr>'
            f'<p:to><p:strVal val="visible"/></p:to></p:set>'
            f'<p:animEffect transition="in" filter="{flt}"><p:cBhvr><p:cTn id="7" dur="500"/><p:tgtEl><p:spTgt spid="{spid}"/></p:tgtEl></p:cBhvr></p:animEffect>'
            f"</p:childTnLst></p:cTn></p:par></p:childTnLst></p:cTn></p:par></p:childTnLst></p:cTn></p:par></p:childTnLst></p:cTn>"
            f'<p:prevCondLst><p:cond evt="onPrev" delay="0"><p:tgtEl><p:sldTgt/></p:tgtEl></p:cond></p:prevCondLst>'
            f'<p:nextCondLst><p:cond evt="onNext" delay="0"><p:tgtEl><p:sldTgt/></p:tgtEl></p:cond></p:nextCondLst>'
            f'</p:seq></p:childTnLst></p:cTn></p:par></p:tnLst><p:bldLst><p:bldP spid="{spid}" grpId="0"/></p:bldLst></p:timing>'
        ),
    )


def set_video_autoplay(slide, spid):
    old = slide.element.find(P + "timing")
    vids = old.findall(".//" + P + "video") if old is not None else []
    timing = etree.fromstring(
        f'<p:timing xmlns:p="{P_NS}"><p:tnLst><p:par><p:cTn id="1" dur="indefinite" restart="never" nodeType="tmRoot"><p:childTnLst>'
        f'<p:seq concurrent="1" nextAc="seek"><p:cTn id="2" dur="indefinite" nodeType="mainSeq"><p:childTnLst>'
        f'<p:par><p:cTn id="3" fill="hold"><p:stCondLst><p:cond delay="0"/></p:stCondLst><p:childTnLst>'
        f'<p:par><p:cTn id="4" fill="hold"><p:stCondLst><p:cond delay="0"/></p:stCondLst><p:childTnLst>'
        f'<p:par><p:cTn id="5" presetID="1" presetClass="mediacall" presetSubtype="0" fill="hold" nodeType="afterEffect">'
        f'<p:stCondLst><p:cond delay="0"/></p:stCondLst><p:childTnLst>'
        f'<p:cmd type="call" cmd="playFrom(0.0)"><p:cBhvr><p:cTn id="6" dur="1" fill="hold"/><p:tgtEl><p:spTgt spid="{spid}"/></p:tgtEl></p:cBhvr></p:cmd>'
        f"</p:childTnLst></p:cTn></p:par></p:childTnLst></p:cTn></p:par></p:childTnLst></p:cTn></p:par></p:childTnLst></p:cTn>"
        f'<p:prevCondLst><p:cond evt="onPrev" delay="0"><p:tgtEl><p:sldTgt/></p:tgtEl></p:cond></p:prevCondLst>'
        f'<p:nextCondLst><p:cond evt="onNext" delay="0"><p:tgtEl><p:sldTgt/></p:tgtEl></p:cond></p:nextCondLst>'
        f"</p:seq></p:childTnLst></p:cTn></p:par></p:tnLst></p:timing>"
    )
    children = timing.find(".//" + P + "cTn[@nodeType='tmRoot']/" + P + "childTnLst")
    nid = 10
    for v in vids:
        for ctn in v.iter(P + "cTn"):
            ctn.set("id", str(nid))
            nid += 1
        children.append(v)
    if not vids:
        children.append(
            etree.fromstring(
                f'<p:video xmlns:p="{P_NS}"><p:cMediaNode vol="80000"><p:cTn id="10" fill="hold" display="0">'
                f'<p:stCondLst><p:cond delay="indefinite"/></p:stCondLst></p:cTn><p:tgtEl><p:spTgt spid="{spid}"/></p:tgtEl></p:cMediaNode></p:video>'
            )
        )
    put_timing(slide, timing)


def main():
    in_dir = sys.argv[1] if len(sys.argv) > 1 else "/workspace/input"
    out_dir = sys.argv[2] if len(sys.argv) > 2 else "/workspace/output"
    os.makedirs(out_dir, exist_ok=True)

    pptx_name = "高速成型线碎屑分离与状态监测装置.pptx"
    if not os.path.exists(os.path.join(in_dir, pptx_name)):
        pptx_name = sorted(
            f
            for f in os.listdir(in_dir)
            if f.endswith(".pptx") and not f.startswith("~$")
        )[0]
    prs = Presentation(os.path.join(in_dir, pptx_name))

    # Move TOC slide to position 2 (index 1), preserving the order of all other slides.
    toc_sld = find_slide(prs, "CONTENTS")
    toc_idx = list(prs.slides).index(toc_sld)
    sld_id_lst = prs.slides._sldIdLst
    toc_el = sld_id_lst[toc_idx]
    sld_id_lst.remove(toc_el)
    sld_id_lst.insert(1, toc_el)

    style_tf(
        find_text_shape(toc_sld, "目录", exact=True).text_frame,
        family="微软雅黑",
        size=40,
    )
    for sec in (
        "项目背景与需求",
        "目标设定与可行性",
        "方案设计与优选",
        "实施过程",
        "效果验证",
        "标准化与展望",
    ):
        style_tf(
            find_text_shape(toc_sld, sec, exact=True).text_frame,
            family="微软雅黑",
            size=30,
        )

    # Update all 19 upper-right corner badges (8 size-only + 11 renumbered).
    corner_updates = {
        "项目定位": None,
        "风险机制：三个要素相互叠加": None,
        "改造前：回收路径长、观察节点少": None,
        "改造目标：把风险链拆开": None,
        "需求转换：从现场声音到关键需求": None,
        "创新借鉴：分割与预先感知": None,
        "目标设定：用可量化指标约束设计": None,
        "可行性论证：从工艺、技术、资源三方面评估": None,
        "模拟试验一：筛分路径验证": "05  验证",
        "模拟试验二：粉料含量与异常蔓延趋势": "05  验证",
        "总体方案：物理分路": "06  方案",
        "研发指标：功能、性能与兼容性": "06  方案",
        "制定对策：任务、目标与交付物": "07  实施",
        "对策实施一：筛分系统设计与加工": "07  实施",
        "对策实施二：可开合观察窗制作": "07  实施",
        "对策实施三：监测画面接入操作位": "07  实施",
        "整体试运行：连续班次结果": "08  验证",
        "效果验证：风险链条被削弱": "08  验证",
        "标准化与巩固措施": "09  巩固",
    }
    for title, new_lbl in corner_updates.items():
        sld = find_slide(prs, title)
        cands = [
            s
            for s in iter_shapes(sld)
            if getattr(s, "has_text_frame", False)
            and s.has_text_frame
            and re.match(r"^\d{2}\s+\S{2}$", s.text_frame.text.strip())
        ]
        badge = min(cands, key=lambda s: s.top or 0)
        if new_lbl:
            set_tf_text(
                badge.text_frame,
                new_lbl,
                family="微软雅黑",
                size=20,
                bold=True,
                rgb="00A6A6",
            )
        else:
            style_tf(badge.text_frame, family="微软雅黑", size=20)

    # Risk mechanism slide: insert 3 uniform PNGs with light-blue borders alongside the 3 cards.
    risk_sld = find_slide(prs, "风险机制：三个要素相互叠加")
    for idx, top_emu in enumerate((1328220, 2928420, 4528620), start=1):
        pic = risk_sld.shapes.add_picture(
            os.path.join(in_dir, f"image_00{idx}.png"),
            10150000,
            top_emu,
            int(Cm(3.20)),
            int(Cm(2.40)),
        )
        pic.line.color.rgb = RGBColor(0x93, 0xC5, 0xFD)
        pic.line.width = Pt(1.5)

    # Table font updates (10pt on 3 slides, 20pt on R&D requirements).
    for title, pt in (
        ("改造前：回收路径长、观察节点少", 10),
        ("需求转换：从现场声音到关键需求", 10),
        ("对策实施二：可开合观察窗制作", 10),
        ("研发指标：功能、性能与兼容性", 20),
    ):
        for shp in iter_shapes(find_slide(prs, title)):
            if getattr(shp, "has_table", False) and shp.has_table:
                for row in shp.table.rows:
                    for cell in row.cells:
                        style_tf(cell.text_frame, family="微软雅黑", size=pt)

    # Video autoplay on '改造前'.
    before_sld = find_slide(prs, "改造前：回收路径长、观察节点少")
    vid = next(
        s
        for s in iter_shapes(before_sld)
        if s.element.find(".//" + A + "videoFile") is not None
    )
    set_video_autoplay(before_sld, vid.shape_id)

    # '改造目标': 3 keywords to 15pt.
    goal_sld = find_slide(prs, "改造目标：把风险链拆开")
    for kw in ("分离", "观察", "维护"):
        style_tf(
            find_text_shape(goal_sld, kw, exact=True).text_frame,
            family="微软雅黑",
            size=15,
        )

    # '创新借鉴': 3 pictures unified to 8.00 x 5.00 cm.
    for pic in pictures(find_slide(prs, "创新借鉴：分割与预先感知")):
        pic.left += (pic.width - int(Cm(8.00))) // 2
        pic.width, pic.height = int(Cm(8.00)), int(Cm(5.00))

    # '目标设定': expand bottom sentence >=50 chars, YaHei 20pt bold #00A6A6.
    tgt_note = find_text_shape(
        find_slide(prs, "目标设定：用可量化指标约束设计"),
        "目标设定采用区间化与功能化表达",
    )
    tgt_note.top, tgt_note.height = 5450000, int(Cm(1.80))
    set_tf_text(
        tgt_note.text_frame,
        "目标设定采用区间化与功能化表达，避免绑定真实生产线专属数据，兼顾不同工况下的适应性与公开技术交流的合规性要求。",
        family="微软雅黑",
        size=20,
        bold=True,
        rgb="00A6A6",
    )

    # Picture entrance animations on 4 slides.
    for title, pid, sub, flt in (
        ("可行性论证：从工艺、技术、资源三方面评估", "10", "0", "fade"),
        ("模拟试验一：筛分路径验证", "21", "1", "wheel(1)"),
        ("对策实施二：可开合观察窗制作", "10", "0", "fade"),
        ("对策实施三：监测画面接入操作位", "9", "0", "dissolve"),
    ):
        sld = find_slide(prs, title)
        set_entrance_anim(sld, pictures(sld)[0].shape_id, pid, sub, flt)

    # '模拟试验一': expand conclusion >=50 chars, YaHei 13pt #334155, box >=9.00x2.00cm.
    pilot_body = find_text_shape(
        find_slide(prs, "模拟试验一：筛分路径验证"), "单层筛面已经能够形成稳定分路"
    )
    pilot_body.top, pilot_body.width, pilot_body.height = (
        4260000,
        int(Cm(9.60)),
        int(Cm(2.60)),
    )
    set_tf_text(
        pilot_body.text_frame,
        "单层筛面已经能够形成稳定分路，有助于分别回收短管料和粉料，后续将验证筛板孔型、导料倾角与箱体密封对连续运行的影响。",
        family="微软雅黑",
        size=13.0,
        rgb="334155",
    )

    # '总体方案': expand design principles to 5 distinct items, YaHei 12.5pt bold #0A1F33.
    plan_sld = find_slide(prs, "总体方案：物理分路")
    for shp in iter_shapes(plan_sld):
        if shp.top == 4800600:
            shp.height = int(Cm(2.50))
    prin = find_text_shape(plan_sld, "不干扰主线控制")
    prin.top, prin.height = 4880000, int(Cm(2.10))
    set_tf_text(
        prin.text_frame,
        "设计原则：1.不干扰主线控制；2.不占用关键通道；3.优先保障清洁维护便利；4.保持监测信号独立隔离；5.实现模块化免工具拆装。",
        family="微软雅黑",
        size=12.5,
        bold=True,
        rgb="0A1F33",
    )

    # '制定对策': update last role cell and preserve 8.7pt YaHei across entire table.
    act_tbl = next(
        s.table
        for s in iter_shapes(find_slide(prs, "制定对策：任务、目标与交付物"))
        if getattr(s, "has_table", False) and s.has_table
    )
    set_tf_text(
        act_tbl.cell(len(act_tbl.rows) - 1, len(act_tbl.columns) - 1).text_frame,
        "项目协调负责人：沈亦然",
        family="微软雅黑",
        size=8.7,
    )
    for row in act_tbl.rows:
        for cell in row.cells:
            style_tf(cell.text_frame, family="微软雅黑", size=8.7)

    # '对策实施一': 3 descriptions to 15pt.
    act1_sld = find_slide(prs, "对策实施一：筛分系统设计与加工")
    for sent in (
        "长孔筛面兼顾分离效率与堵塞风险",
        "让物料在自重与振动下自然前移",
        "减少粉料外逸和箱体边缘堆积",
    ):
        style_tf(find_text_shape(act1_sld, sent).text_frame, family="微软雅黑", size=15)

    # '整体试运行': replace table with 6x4 Excel data (24.07x10.59cm), keep D2/D4 blank, keep photo & result text.
    wb = openpyxl.load_workbook(os.path.join(in_dir, "对比分析表.xlsx"), data_only=True)
    rows_data = [
        list(r[:4]) for r in wb.active.iter_rows(min_row=1, max_row=6, values_only=True)
    ]
    rows_data[1][3], rows_data[3][3] = None, None

    trial_sld = find_slide(prs, "整体试运行：连续班次结果")
    old_tbl_shp = next(
        s
        for s in iter_shapes(trial_sld)
        if getattr(s, "has_table", False) and s.has_table
    )
    old_tbl_shp._element.getparent().remove(old_tbl_shp._element)
    for shp in iter_shapes(trial_sld):
        if shp.top is not None and 4750000 <= shp.top <= 5200000:
            shp.top += 250000
    mon_pic = pictures(trial_sld)[0]
    mon_pic.left, mon_pic.width = 8946000, int(Cm(8.85))

    tw, th = int(round(Cm(24.07))), int(round(Cm(10.59)))
    gf = trial_sld.shapes.add_table(6, 4, 180000, 1115568, tw, th)
    gf.width, gf.height = tw, th
    for c_idx, cw in enumerate((1285200, 2340000, 2340000, tw - 5965200)):
        gf.table.columns[c_idx].width = cw
    for r_idx in range(6):
        gf.table.rows[r_idx].height = th // 6
        for c_idx in range(4):
            val = rows_data[r_idx][c_idx]
            cell = gf.table.cell(r_idx, c_idx)
            if val is None or not str(val).strip():
                cell.text = ""
            else:
                set_tf_text(
                    cell.text_frame,
                    str(val).strip(),
                    family="微软雅黑",
                    size=10.5,
                    bold=(r_idx == 0),
                )

    res_shp = find_text_shape(trial_sld, "平均分离率约89.8%")
    for para in res_shp.text_frame.paragraphs:
        for run in para.runs:
            if norm(run.text) and "结果显示" not in run.text:
                style_run(run, family="宋体", size=12.8, bold=True, rgb="111827")

    # '效果验证': red circle above '燃料侧', yellow circle above '发现侧' (leave '处置侧' untouched).
    eff_sld = find_slide(prs, "效果验证：风险链条被削弱")
    for lbl, hex_clr in (("燃料侧", "EF4444"), ("发现侧", "EAB308")):
        lab = find_text_shape(eff_sld, lbl, exact=True)
        cx = lab.left + lab.width / 2
        circ = min(
            (
                s
                for s in iter_shapes(eff_sld)
                if s.width
                and 360000 <= s.width <= 1260000
                and abs(s.width - s.height) <= 54000
                and s.top + s.height <= lab.top + lab.height
            ),
            key=lambda s: abs(s.left + s.width / 2 - cx),
        )
        circ.fill.solid()
        circ.fill.fore_color.rgb = RGBColor.from_string(hex_clr)

    # Single-line font size adjustments across remaining slides.
    for title, key, exact, pt in (
        ("模拟试验二：粉料含量与异常蔓延趋势", "本试验仅用于工艺趋势判断", False, 20),
        ("研发指标：功能、性能与兼容性", "指标已经转为公开交流口径", False, 20),
        ("标准化与巩固措施", "下一步：", False, 20),
        ("总结与展望", "后续方向：", False, 20),
        ("总结与展望", "总结与展望", True, 40),
        ("感谢聆听", "感谢聆听", True, 40),
    ):
        style_tf(
            find_text_shape(find_slide(prs, title), key, exact=exact).text_frame,
            family="微软雅黑",
            size=pt,
        )

    prs.save(os.path.join(out_dir, pptx_name))


if __name__ == "__main__":
    main()
