#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Deterministic reference solver for the艺术漆北区销售额提升方案 PPTX task.

Template ambiguities documented:
1. 模版.pptx contains two product-brochure slides (slide1 cover, slide2 dark-blue/gold
   closing block) plus corporate slideMasters/slideLayouts with logos and footer notices.
   slide1's product cover elements are replaced by the requested scheme title over the
   light-to-medium-light green gradient, while slide2 is moved to the final page (slide 30)
   as the template closing block ("结尾板块") with a green gradient, subdued template artwork and 宋体 text.
2. Added TOC, section, and body slides reuse a clean layout under the template's logo/notice
   slideMaster so all masters, layouts, footer notices, and packaged media remain intact.
3. "同一页面动画自动出来，换页之后动画通过单击召唤" is implemented on each body slide as:
   L2 title enters On Click (Fade, clickEffect, delay=indefinite) followed automatically by
   body text After Previous (Wipe, afterEffect).
"""

import os
import re
import sys
from lxml import etree
from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_SHAPE, MSO_SHAPE_TYPE
from pptx.enum.text import PP_ALIGN
from pptx.util import Emu, Pt

NS_A = "http://schemas.openxmlformats.org/drawingml/2006/main"
NS_P = "http://schemas.openxmlformats.org/presentationml/2006/main"
COVER_TITLE = "艺术漆北区销售额提升方案"

SECTIONS = [
    ("一、市场趋势与消费升级", [
        ("1.1 市场扩容趋势", "2026年，艺术涂料市场仍处于快速扩容阶段。随着居民家装需求从“基础居住”转向“个性表达、质感升级和环保安心”，艺术漆在内墙涂料中的渗透率仍有较大提升空间。"),
        ("1.2 消费需求变化", "年轻消费群体逐渐成为家装决策主力，他们更关注空间氛围、色彩搭配、材质表现和整体设计感。这一变化推动艺术漆从小众装饰材料逐步走向主流家装品类，也为墙面美学消费打开了更大的增长空间。"),
    ]),
    ("二、重点城市增长机会", [
        ("2.1 改善型住房需求释放", "华北重点城市的市场机会主要来自改善型住房需求和存量房翻新需求。一线核心城市在楼市政策调整后，二手房交易和改善型装修需求有所释放，城市更新项目也带动了墙面翻新、精装升级和局部改造需求。"),
        ("2.2 存量房翻新潜力", "环渤海重点城市在老旧小区改造、存量住宅更新和家庭局部焕新方面具备较大潜力。家居建材行业的增长重心正在从新房增量逐步转向存量房精细化改造，艺术漆可借此切入局部焕新、整屋翻新和品质升级等消费场景。"),
    ]),
    ("三、行业竞争与品牌机遇", [
        ("3.1 竞争格局变化", "艺术漆赛道已进入品牌集中发力阶段。行业头部企业正在通过环保体系、产品质感、终端体验和设计师渠道抢占消费者心智，部分品牌在零售端和工程端已形成一定先发优势。"),
        ("3.2 品牌突破方向", "涂料行业受原材料、环保标准和产品升级影响，价格体系可能继续调整。对于“澜庭漆艺”而言，应借助环保标准升级和审美消费提升的窗口期，强化其在环保、美学和整体空间解决方案上的差异化优势。"),
    ]),
    ("四、年度发展目标", [
        ("4.1 经营增长目标", "本方案建议将2026年北区艺术漆业务目标设定为销售额同比增长不低于20%，重点城市市场份额提升3—5个百分点，新增艺术漆专卖店或店中店约30家，核心经销商数量提升约20%。"),
        ("4.2 品牌认知目标", "品牌层面应集中塑造“澜庭漆艺=墙面美学解决方案专家”的认知，在重点城市实现目标客群认知度明显提升，并通过终端体验、设计师推荐和用户口碑形成持续转化。"),
    ]),
    ("五、核心产品体系", [
        ("5.1 主推系列定位", "核心策略上，应以“艺境家”艺术漆系列为主引擎，以“色感共生”搭配体系作为消费沟通纽带。该体系可围绕不同生活氛围建立色盘组合，将乳胶漆色彩、艺术漆质感和空间风格整合在同一套选择逻辑中。"),
        ("5.2 消费决策简化", "相比单纯销售单品，更应向用户传递“已经搭配好的整体墙面方案”。通过统一色彩、质感和风格表达，降低消费者在艺术漆选购过程中的搭配难度，让用户像选择成套软装或妆容方案一样选择墙面效果。"),
    ]),
    ("六、产品组合与差异化卖点", [
        ("6.1 产品矩阵设计", "产品策略应形成高端引流、中端走量和工程适配三类组合。高端系列可主打通透光感、细腻肌理和静奢风格，用于旗舰店展示和高预算客户转化；中端系列则围绕不同氛围色盘，提供多价位、多风格的艺术漆组合；工程系列则面向精装房、旧改项目和商业空间，推出更适合批量施工、成本控制和效果稳定的产品包装。"),
        ("6.2 核心卖点提炼", "在产品传播中，应重点突出环保领先、色质统一、专业美学支持和施工标准化等核心卖点。通过“环保安心+美学搭配+稳定施工”的组合表达，建立产品与普通墙面材料之间的差异。"),
    ]),
    ("七、多渠道拓展策略", [
        ("7.1 零售终端升级", "渠道策略应围绕零售终端、家装公司、工长群体和工程项目四条路径展开。重点城市旗舰店可进行“艺境家”主题化升级，设置沉浸式样板区和色盘体验区，让消费者直观看到不同墙面效果在真实空间中的呈现；建材市场可布局店中店或艺术漆专区，配套样板、选色设备和导购培训。"),
        ("7.2 家装与工程渠道拓展", "家装公司与设计师渠道可通过战略合作、设计沙龙、样板间植入和推荐激励提升转化效率；工长渠道可通过培训认证、标杆评选和施工支持，稳定最终落地效果；工程渠道则重点跟进城市更新、精装房和商业空间项目，形成零售与项目双轮驱动。"),
    ]),
    ("八、整合营销与本地转化", [
        ("8.1 线上内容种草", "营销层面应以内容种草、本地化投放和城市主题活动为主线。线上可在生活方式内容平台、短视频平台和私域社群持续输出艺术漆案例、施工过程、前后对比和搭配攻略，形成从认知到咨询再到到店体验的闭环。"),
        ("8.2 线下活动转化", "线下可围绕核心城市打造“墙面美学季”“旧房焕新节”“双城联动年终礼”等主题活动。促销方式上，可结合老带新、小区团购、完工晒家评选、设计师联合案例等方式提升裂变传播和本地转化效率。"),
    ]),
    ("九、服务体系与执行保障", [
        ("9.1 服务体系升级", "服务与执行保障是方案落地的关键。建议推出“艺术漆焕新”专属服务包，涵盖免费上门勘测、数字化选色、专业施工、质量验收和售后回访，并针对存量房用户提供“住着改”、局部翻新、旧墙快速评估和样板小区服务。"),
        ("9.2 经销商赋能与组织保障", "经销商端应提供产品培训、销售培训、线上获客培训、样品支持、门店补贴和销售激励。执行上可成立北区“艺境家”专项工作小组，由销售、市场、渠道、培训和工程团队协同推进，按月复盘门店升级、渠道拓展、活动转化和销售达成情况，确保全年目标稳步落地。"),
    ]),
]

BG_XML = (
    f'<p:bg xmlns:p="{NS_P}" xmlns:a="{NS_A}"><p:bgPr><a:gradFill rotWithShape="1"><a:gsLst>'
    '<a:gs pos="0"><a:srgbClr val="EAF7EC"/></a:gs>'
    '<a:gs pos="50000"><a:srgbClr val="D2EED7"/></a:gs>'
    '<a:gs pos="100000"><a:srgbClr val="A8DDB5"/></a:gs>'
    '</a:gsLst><a:lin ang="5400000" scaled="1"/></a:gradFill><a:effectLst/></p:bgPr></p:bg>'
)


def iter_shapes(shapes):
    for sh in shapes:
        yield sh
        if hasattr(sh, "shapes"):
            yield from iter_shapes(sh.shapes)


def set_run_songti(run, size_pt=None, bold=None, color=None):
    if size_pt is not None:
        run.font.size = Pt(size_pt)
    if bold is not None:
        run.font.bold = bold
    if color is not None:
        run.font.color.rgb = color
    run.font.name = "宋体"
    r_pr = run._r.get_or_add_rPr()
    latin = r_pr.find(f"{{{NS_A}}}latin")
    pos = list(r_pr).index(latin) + 1 if latin is not None else len(r_pr)
    for tag in ("cs", "ea"):
        el = r_pr.find(f"{{{NS_A}}}{tag}")
        if el is None:
            el = etree.Element(f"{{{NS_A}}}{tag}")
            r_pr.insert(pos, el)
        el.set("typeface", "宋体")


def set_theme_songti(prs):
    for part in prs.part.package.iter_parts():
        if not str(part.partname).startswith("/ppt/theme/theme"):
            continue
        root = getattr(part, "_element", None)
        from_blob = root is None
        if from_blob:
            root = etree.fromstring(part.blob)
        for kind in ("majorFont", "minorFont"):
            for node in root.findall(f".//{{{NS_A}}}{kind}"):
                ea = node.find(f"{{{NS_A}}}ea")
                if ea is None:
                    ea = etree.SubElement(node, f"{{{NS_A}}}ea")
                ea.set("typeface", "宋体")
                for fnt in node.findall(f"{{{NS_A}}}font"):
                    if fnt.get("script") in ("Hans", "Hant"):
                        fnt.set("typeface", "宋体")
        if from_blob:
            part._blob = etree.tostring(root, xml_declaration=True, encoding="UTF-8", standalone=True)


def pick_layout(prs):
    def master_ok(m):
        xml = etree.tostring(m._element, encoding="unicode")
        txt = re.sub(r"<[^>]+>", "", xml).replace(" ", "")
        return ("内部培训请勿传播" in txt and bool(re.search(r'name="[^"]*logo[^"]*"', xml, re.I))
                and ("<p:pic>" in xml or "<p:grpSp>" in xml))

    pref = [s.slide_layout.slide_master for s in prs.slides if master_ok(s.slide_layout.slide_master)]
    master = (pref or [m for m in prs.slide_masters if master_ok(m)] or [prs.slide_masters[0]])[0]
    scored = [((ly._element.get("showMasterSp") == "0",
                sum(1 for sh in ly.shapes if not sh.is_placeholder),
                sum(1 for sh in ly.shapes if sh.is_placeholder)), ly) for ly in master.slide_layouts]
    scored.sort(key=lambda x: x[0])
    return scored[0][1], master_ok


def add_text(slide, left, top, w, h, text, size_pt, bold=False, align=PP_ALIGN.LEFT,
             wrap=False, color=RGBColor(0x14, 0x36, 0x22)):
    tb = slide.shapes.add_textbox(Emu(left), Emu(top), Emu(w), Emu(h))
    tf = tb.text_frame
    tf.word_wrap = wrap
    if not wrap:
        tf.margin_left = tf.margin_right = Emu(0)
    p = tf.paragraphs[0]
    p.alignment = align
    if wrap:
        p.line_spacing = 1.35
    r = p.add_run()
    r.text = text.strip()
    set_run_songti(r, size_pt=size_pt, bold=bold, color=color)
    return tb


def add_body_timing(slide, title_id, body_id):
    xml = (
        f'<p:timing xmlns:p="{NS_P}"><p:tnLst><p:par>'
        '<p:cTn id="1" dur="indefinite" restart="never" nodeType="tmRoot"><p:childTnLst>'
        '<p:seq concurrent="1" nextAc="seek">'
        '<p:cTn id="2" dur="indefinite" nodeType="mainSeq"><p:childTnLst><p:par>'
        '<p:cTn id="3" fill="hold"><p:stCondLst><p:cond delay="indefinite"/></p:stCondLst><p:childTnLst>'
        '<p:par><p:cTn id="4" fill="hold"><p:stCondLst><p:cond delay="0"/></p:stCondLst><p:childTnLst><p:par>'
        '<p:cTn id="5" presetID="10" presetClass="entr" presetSubtype="0" fill="hold" nodeType="clickEffect">'
        '<p:stCondLst><p:cond delay="0"/></p:stCondLst><p:childTnLst>'
        f'<p:set><p:cBhvr><p:cTn id="6" dur="1" fill="hold"><p:stCondLst><p:cond delay="0"/></p:stCondLst></p:cTn>'
        f'<p:tgtEl><p:spTgt spid="{title_id}"/></p:tgtEl><p:attrNameLst><p:attrName>style.visibility</p:attrName></p:attrNameLst></p:cBhvr>'
        '<p:to><p:strVal val="visible"/></p:to></p:set>'
        f'<p:animEffect transition="in" filter="fade"><p:cBhvr><p:cTn id="7" dur="500"/><p:tgtEl><p:spTgt spid="{title_id}"/></p:tgtEl></p:cBhvr></p:animEffect>'
        '</p:childTnLst></p:cTn></p:par></p:childTnLst></p:cTn></p:par>'
        '<p:par><p:cTn id="8" fill="hold"><p:stCondLst><p:cond delay="500"/></p:stCondLst><p:childTnLst><p:par>'
        '<p:cTn id="9" presetID="22" presetClass="entr" presetSubtype="4" fill="hold" nodeType="afterEffect">'
        '<p:stCondLst><p:cond delay="0"/></p:stCondLst><p:childTnLst>'
        f'<p:set><p:cBhvr><p:cTn id="10" dur="1" fill="hold"><p:stCondLst><p:cond delay="0"/></p:stCondLst></p:cTn>'
        f'<p:tgtEl><p:spTgt spid="{body_id}"/></p:tgtEl><p:attrNameLst><p:attrName>style.visibility</p:attrName></p:attrNameLst></p:cBhvr>'
        '<p:to><p:strVal val="visible"/></p:to></p:set>'
        f'<p:animEffect transition="in" filter="wipe(down)"><p:cBhvr><p:cTn id="11" dur="500"/><p:tgtEl><p:spTgt spid="{body_id}"/></p:tgtEl></p:cBhvr></p:animEffect>'
        '</p:childTnLst></p:cTn></p:par></p:childTnLst></p:cTn></p:par>'
        '</p:childTnLst></p:cTn></p:par></p:childTnLst></p:cTn>'
        '<p:prevCondLst><p:cond evt="onPrev" delay="0"><p:tgtEl><p:sldTgt/></p:tgtEl></p:cond></p:prevCondLst>'
        '<p:nextCondLst><p:cond evt="onNext" delay="0"><p:tgtEl><p:sldTgt/></p:tgtEl></p:cond></p:nextCondLst>'
        '</p:seq></p:childTnLst></p:cTn></p:par></p:tnLst>'
        f'<p:bldLst><p:bldP spid="{title_id}" grpId="0"/><p:bldP spid="{body_id}" grpId="0"/></p:bldLst></p:timing>'
    )
    sld = slide._element
    ext = sld.find(f"{{{NS_P}}}extLst")
    sld.insert(list(sld).index(ext), etree.fromstring(xml)) if ext is not None else sld.append(etree.fromstring(xml))


def solve(in_arg="/workspace/input", out_arg="/workspace/output"):
    if os.path.isfile(in_arg):
        tpl_path = in_arg
    else:
        cand = os.path.join(in_arg, "模版.pptx")
        tpl_path = cand if os.path.isfile(cand) else os.path.join(
            in_arg, sorted(f for f in os.listdir(in_arg) if f.lower().endswith(".pptx") and not f.startswith("~$"))[0])
    out_path = out_arg if out_arg.lower().endswith(".pptx") else os.path.join(out_arg, f"{COVER_TITLE}.pptx")
    os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)

    prs = Presentation(tpl_path)
    prs.slide_width, prs.slide_height = Emu(12192000), Emu(6858000)
    set_theme_songti(prs)
    layout, master_ok = pick_layout(prs)
    sld_ids = prs.slides._sldIdLst
    tail_sld_id = sld_ids[1]

    def clean_slide(sl):
        for sh in list(sl.shapes):
            sh._element.getparent().remove(sh._element)
        return sl

    if master_ok(prs.slides[0].slide_layout.slide_master):
        cover = clean_slide(prs.slides[0])
    else:
        cover = clean_slide(prs.slides.add_slide(layout))
        new_id = sld_ids[-1]
        sld_ids.remove(new_id)
        sld_ids.remove(sld_ids[0])
        sld_ids.insert(0, new_id)
    add_text(cover, 496000, 2650000, 11200000, 1300000, COVER_TITLE, 68, bold=True, align=PP_ALIGN.CENTER)

    toc = clean_slide(prs.slides.add_slide(layout))
    add_text(toc, 720000, 540000, 10752000, 760000, "目录", 36, bold=True)
    for idx, (l1, _) in enumerate(SECTIONS):
        col, row = (0, idx) if idx < 5 else (1, idx - 5)
        add_text(toc, 900000 + col * 5400000, 1650000 + row * 760000, 5100000, 560000, l1, 22,
                 color=RGBColor(0x1C, 0x3D, 0x2A))

    for l1, blocks in SECTIONS:
        sec = clean_slide(prs.slides.add_slide(layout))
        add_text(sec, 496000, 2750000, 11200000, 1200000, l1, 60, bold=True, align=PP_ALIGN.CENTER)
        for l2, body in blocks:
            bs = clean_slide(prs.slides.add_slide(layout))
            tr = add_text(bs, 720000, 540000, 10752000, 700000, l2, 32, bold=True, wrap=True)
            fr = bs.shapes.add_shape(MSO_SHAPE.RECTANGLE, Emu(720000), Emu(1500000), Emu(10752000), Emu(3660000))
            fr.fill.background()
            fr.shadow.inherit = False
            fr.line.color.rgb = RGBColor(0xEB, 0x6B, 0x0A)
            fr.line.width = Pt(3)
            br = add_text(bs, 980000, 1780000, 10232000, 3100000, body, 24, wrap=True,
                          color=RGBColor(0x1F, 0x2E, 0x24))
            add_body_timing(bs, tr.shape_id, br.shape_id)

    sld_ids.remove(tail_sld_id)
    sld_ids.append(tail_sld_id)
    for sh in list(prs.slides[-1].shapes):
        if sh.shape_type == MSO_SHAPE_TYPE.PICTURE:
            blip = sh._element.find(f".//{{{NS_A}}}blip")
            etree.SubElement(blip, f"{{{NS_A}}}alphaModFix", amt="18000")
        if not sh.has_text_frame:
            continue
        if not sh.text_frame.text.strip():
            sh._element.getparent().remove(sh._element)
            continue
        for para in sh.text_frame.paragraphs:
            for run in para.runs:
                set_run_songti(run, color=RGBColor(0x14, 0x36, 0x22))

    for sl in prs.slides:
        c_sld = sl._element.find(f"{{{NS_P}}}cSld")
        old_bg = c_sld.find(f"{{{NS_P}}}bg")
        if old_bg is not None:
            c_sld.remove(old_bg)
        c_sld.insert(0, etree.fromstring(BG_XML))
        for sh in iter_shapes(sl.shapes):
            if getattr(sh, "has_text_frame", False):
                for para in sh.text_frame.paragraphs:
                    for run in para.runs:
                        set_run_songti(run)

    prs.save(out_path)


if __name__ == "__main__":
    solve(sys.argv[1] if len(sys.argv) > 1 else "/workspace/input",
          sys.argv[2] if len(sys.argv) > 2 else "/workspace/output")
