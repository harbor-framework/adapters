"""Update the report navigation, editable state diagram and section typography."""

import copy
import os
import sys
from lxml import etree
from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_CONNECTOR, MSO_SHAPE, MSO_SHAPE_TYPE
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.oxml.ns import qn
from pptx.util import Pt

CM = 360000
ICON = "\uf084"
DARK = RGBColor(0x1F, 0x29, 0x37)
LINE_CLR = RGBColor(0x33, 0x33, 0x33)


def is_yahei(name):
    return bool(name) and any(k in name for k in ("雅黑", "YaHei", "黑体", "SimHei"))


def set_font(run, name="微软雅黑", size=None, color=None, bold=None):
    if size is not None:
        run.font.size = Pt(size)
    if bold is not None:
        run.font.bold = bold
    if color is not None:
        run.font.color.rgb = color
    if name:
        run.font.name = name
        rPr = run._r.get_or_add_rPr()
        ea = rPr.find(qn("a:ea"))
        if ea is None:
            ea = etree.Element(qn("a:ea"))
            rPr.find(qn("a:latin")).addnext(ea)
        ea.set("typeface", name)


def clone_shape(slide, shape):
    new_el = copy.deepcopy(shape._element)
    max_id = max((int(e.get("id", 0)) for e in slide._element.iter(qn("p:cNvPr"))), default=1)
    cNvPr = new_el.find(".//" + qn("p:cNvPr"))
    if cNvPr is not None:
        cNvPr.set("id", str(max_id + 1))
    sp_tree = slide.shapes._spTree
    ext = sp_tree.find(qn("p:extLst"))
    ext.addprevious(new_el) if ext is not None else sp_tree.append(new_el)
    return list(slide.shapes)[-1]


def set_single_text(shape, text, size=None):
    for idx, p in enumerate(shape.text_frame.paragraphs):
        if idx == 0 and p.runs:
            p.runs[0].text = text
            if size is not None:
                p.runs[0].font.size = Pt(size)
            for r in p.runs[1:]:
                r._r.getparent().remove(r._r)
        elif idx > 0:
            p._p.getparent().remove(p._p)


def style_map(slide):
    out = {}
    for sh in slide.shapes:
        if not sh.has_text_frame:
            continue
        for p in sh.text_frame.paragraphs:
            for r in p.runs:
                if r.text.strip() and ICON not in r.text:
                    sz = r.font.size.pt if r.font.size else None
                    fn = r.font.name if is_yahei(r.font.name) else "微软雅黑"
                    out[sh.name] = (fn, sz, sh.height)
                    break
            if sh.name in out:
                break
    return out


def add_arrow(slide, pts, head_dir):
    tx, ty = pts[-1]
    dx = -0.25 if head_dir == "R" else (0.25 if head_dir == "L" else 0.0)
    dy = -0.25 if head_dir == "D" else (0.25 if head_dir == "U" else 0.0)
    adj = list(pts[:-1]) + [(tx + dx, ty + dy)]
    for (x0, y0), (x1, y1) in zip(adj, adj[1:]):
        c = slide.shapes.add_connector(
            MSO_CONNECTOR.STRAIGHT, int(x0 * CM), int(y0 * CM), int(x1 * CM), int(y1 * CM)
        )
        c.line.color.rgb = LINE_CLR
        c.line.width = Pt(1.75)
    sz = 0.32
    hx = tx - sz if head_dir == "R" else (tx if head_dir == "L" else tx - sz / 2)
    hy = ty - sz if head_dir == "D" else (ty if head_dir == "U" else ty - sz / 2)
    hd = slide.shapes.add_shape(
        MSO_SHAPE.ISOSCELES_TRIANGLE, int(hx * CM), int(hy * CM), int(sz * CM), int(sz * CM)
    )
    hd.rotation = {"U": 0, "R": 90, "D": 180, "L": 270}[head_dir]
    hd.fill.solid()
    hd.fill.fore_color.rgb = LINE_CLR
    hd.line.fill.background()


def solve(in_dir="/workspace/input", out_dir="/workspace/output"):
    os.makedirs(out_dir, exist_ok=True)
    fname = sorted(f for f in os.listdir(in_dir) if f.lower().endswith(".pptx") and not f.startswith("~$"))[0]
    prs = Presentation(os.path.join(in_dir, fname))

    # 1) Slide 1: update presenter name and email without overlapping "Research presentation"
    for sh in prs.slides[0].shapes:
        if sh.has_text_frame and "汇报人" in sh.text_frame.text:
            sh.width = int(11.0 * CM)
            sh.text_frame.word_wrap = False
            for p in sh.text_frame.paragraphs:
                if "汇报人" in p.text:
                    icons = [r for r in p.runs if ICON in r.text and "汇报人" not in r.text]
                    txts = [r for r in p.runs if r not in icons]
                    if txts:
                        pre = ICON if (not icons and ICON in txts[0].text) else ""
                        txts[0].text = pre + "汇报人：陈前康 邮箱:896700205@qq.com"
                        for r in txts[1:]:
                            r._r.getparent().remove(r._r)

    # 2) Slide 2: add TOC item 05 ("研究结论") and align all 5 cards uniformly
    s2 = prs.slides[1]
    norm = lambda s: "".join(s.text_frame.text.split()) if s.has_text_frame else ""
    cards = sorted(
        [s for s in s2.shapes if s.shape_type not in (MSO_SHAPE_TYPE.PICTURE, MSO_SHAPE_TYPE.LINE, MSO_SHAPE_TYPE.GROUP)
         and 4 * CM <= s.width <= 9 * CM and 6 * CM <= s.height <= 10 * CM and 5 * CM <= s.top <= 9 * CM],
        key=lambda s: s.left,
    )
    nums = sorted([s for s in s2.shapes if norm(s) in {"-01-", "-02-", "-03-", "-04-"}], key=lambda s: s.left)
    ttls = sorted([s for s in s2.shapes if norm(s) in {"研究背景", "研究思路", "项目进展", "问题讨论"}], key=lambda s: s.left)
    dscs = sorted([s for s in s2.shapes if norm(s) and int(10.5 * CM) <= s.top <= int(12.8 * CM)], key=lambda s: s.left)
    num_sz = next((r.font.size.pt for s in nums for p in s.text_frame.paragraphs for r in p.runs if r.font.size), 27)
    ttl_sz = next((r.font.size.pt for s in ttls for p in s.text_frame.paragraphs for r in p.runs if r.font.size), 23)
    cards.append(clone_shape(s2, cards[3]))
    nums.append(clone_shape(s2, nums[3]))
    ttls.append(clone_shape(s2, ttls[3]))
    dscs.append(clone_shape(s2, dscs[2]))
    set_single_text(nums[4], "-05-", num_sz)
    set_single_text(ttls[4], "研究结论", ttl_sz)
    set_single_text(dscs[4], "对研究价值、阶段成果、技术难点和后续方向进行归纳，形成完整结论。")
    cw, gap = int(5.2 * CM), int(0.95 * CM)
    sx = (prs.slide_width - (5 * cw + 4 * gap)) // 2
    for i in range(5):
        cx = sx + i * (cw + gap)
        cards[i].left, cards[i].top, cards[i].width, cards[i].height = cx, cards[0].top, cw, cards[0].height
        nums[i].left, nums[i].top = cx + (cw - nums[i].width) // 2, nums[3].top
        ttls[i].left, ttls[i].width, ttls[i].top = cx, cw, ttls[3].top
        dscs[i].left, dscs[i].width = cx + int(0.3 * CM), cw - int(0.6 * CM)

    # 3) Slides 9, 15, 22, 28, 33: match Slide 3 font family and sizes
    s3_map, s1_map = style_map(prs.slides[2]), style_map(prs.slides[0])
    t_fn, t_sz, t_h = s3_map.get("项目图形元素-13", ("微软雅黑", 54, int(2.56 * CM)))
    t_sz = t_sz if (t_sz and 50 <= t_sz <= 56) else 54
    b_fn, b_sz, _ = s3_map.get("项目图形元素-17", ("微软雅黑", 13, 0))
    b_sz = b_sz if (b_sz and 11 <= b_sz <= 15) else 13
    for idx in (8, 14, 21, 27, 32):
        for sh in prs.slides[idx].shapes:
            if not sh.has_text_frame:
                continue
            is_big = sh.name in ("项目图形元素-13", "项目图形元素-2")
            if is_big and idx != 32:
                sh.height = t_h
            ref = s3_map.get(sh.name) or s1_map.get(sh.name) or (b_fn, b_sz, 0)
            sz = t_sz if is_big else min(ref[1] or b_sz, 36)
            fn = t_fn if is_big else (ref[0] or b_fn)
            for p in sh.text_frame.paragraphs:
                for r in p.runs:
                    if ICON in r.text and not is_big:
                        r.font.size = Pt(b_sz)
                    else:
                        set_font(r, fn, sz)

    # 4) Slide 19: keep background, top nav bar and logo; replace body with editable flowchart
    s19 = prs.slides[18]
    all_txt = lambda s: "".join(all_txt(c) for c in s.shapes) if s.shape_type == MSO_SHAPE_TYPE.GROUP else (s.text_frame.text if s.has_text_frame else "")
    for sh in list(s19.shapes):
        keep_bg = sh.shape_type != MSO_SHAPE_TYPE.PICTURE and sh.left == 0 and sh.top == 0 and sh.width >= prs.slide_width - 5000
        keep_hdr = (sh.top < int(1.6 * CM) and sh.height < int(3.5 * CM)) or (
            sh.top < int(2.5 * CM) and any(k in all_txt(sh) for k in ("研究背景", "研究思路"))
        )
        if not (keep_bg or keep_hdr):
            sh._element.getparent().remove(sh._element)

    ttl = s19.shapes.add_textbox(int(11.93 * CM), int(2.55 * CM), int(10.0 * CM), int(0.9 * CM))
    tp = ttl.text_frame.paragraphs[0]
    tp.alignment = PP_ALIGN.CENTER
    set_font(tp.add_run(), "微软雅黑", 20, DARK, True)
    tp.runs[0].text = "设备指示状态切换流程图"

    node_specs = [
        (14.9, 4.0, "DAE8FC", "1F4E79", ["Q1", "00", "主背景：浅蓝", "线框：深蓝"]),
        (19.8, 8.4, "FFF5B8", "D9480F", ["Q2", "01", "主背景：浅黄", "线框：橙红"]),
        (14.9, 12.8, "FAD9E6", "9B1D64", ["Q3", "11", "主背景：浅粉", "线框：紫红"]),
        (10.0, 8.4, "C8E6C9", "1B5E20", ["Q4", "10", "主背景：浅绿", "线框：墨绿"]),
    ]
    for nx, ny, fhex, lhex, lines in node_specs:
        nd = s19.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, int(nx * CM), int(ny * CM), int(4.0 * CM), int(2.8 * CM))
        nd.adjustments[0] = 0.15
        nd.fill.solid()
        nd.fill.fore_color.rgb = RGBColor.from_string(fhex)
        nd.line.color.rgb = RGBColor.from_string(lhex)
        nd.line.width = Pt(2.25)
        tf = nd.text_frame
        tf.word_wrap = True
        tf.vertical_anchor = MSO_ANCHOR.MIDDLE
        tf.margin_left = tf.margin_right = tf.margin_top = tf.margin_bottom = Pt(3)
        lines = [f"{lines[0]} {lines[1]}", *lines[2:]]
        for li, line in enumerate(lines):
            p = tf.paragraphs[0] if li == 0 else tf.add_paragraph()
            p.alignment = PP_ALIGN.CENTER
            r = p.add_run()
            r.text = line
            set_font(r, "微软雅黑", 11, DARK, li == 0)

    for pts, hdir in [
        ([(10.9, 8.4), (10.9, 4.6), (14.9, 4.6)], "R"),
        ([(14.9, 6.1), (12.9, 6.1), (12.9, 8.4)], "D"),
        ([(18.9, 5.3), (21.8, 5.3), (21.8, 8.4)], "D"),
        ([(19.8, 9.8), (14.0, 9.8)], "L"),
        ([(21.8, 11.2), (21.8, 14.2), (18.9, 14.2)], "L"),
        ([(12.0, 11.2), (12.0, 14.2), (14.9, 14.2)], "R"),
        ([(16.1, 15.6), (16.1, 16.8), (17.7, 16.8), (17.7, 15.6)], "U"),
        ([(10.0, 9.1), (8.8, 9.1), (8.8, 10.5), (10.0, 10.5)], "R"),
    ]:
        add_arrow(s19, pts, hdir)

    for txt, lx, ly in [
        ("Y=1", 10.9, 3.8), ("N=0", 12.8, 6.3), ("X=1", 20.2, 4.5), ("M=0", 16.1, 8.9),
        ("T↑", 22.0, 13.0), ("R=1", 10.2, 13.0), ("P=0", 16.1, 16.9), ("Z=1", 7.1, 9.45),
    ]:
        lb = s19.shapes.add_textbox(int(lx * CM), int(ly * CM), int(1.6 * CM), int(0.7 * CM))
        lb.text_frame.word_wrap = False
        lb.text_frame.margin_left = lb.text_frame.margin_right = lb.text_frame.margin_top = lb.text_frame.margin_bottom = 0
        lp = lb.text_frame.paragraphs[0]
        lp.alignment = PP_ALIGN.CENTER
        lr = lp.add_run()
        lr.text = txt
        set_font(lr, "微软雅黑", 12, DARK, True)

    prs.save(os.path.join(out_dir, fname))


if __name__ == "__main__":
    solve(
        sys.argv[1] if len(sys.argv) > 1 else "/workspace/input",
        sys.argv[2] if len(sys.argv) > 2 else "/workspace/output",
    )
