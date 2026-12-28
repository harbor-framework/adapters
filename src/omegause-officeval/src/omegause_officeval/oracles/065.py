"""Add the linked spinner activity to the tenth slide of the released lesson."""

import math
from copy import copy
from pathlib import Path
import posixpath
import sys
from tempfile import TemporaryDirectory
from zipfile import ZipFile
from lxml import etree as ET

P = "http://schemas.openxmlformats.org/presentationml/2006/main"
A = "http://schemas.openxmlformats.org/drawingml/2006/main"
R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
CM = 360000
SECTOR_COLORS = ("FF6B6B", "FFA94D", "FFD43B", "69DB7C", "38D9A9", "4DABF7", "748FFC", "DA77F2")


def make_sp(sid, name, x, y, w, h, prst="rect", cust_pts=None, fill=None,
            line=None, line_w=19050, text=None, font_pt=18, text_clr="FFFFFF", tx_box=False):
    sp = ET.Element(f"{{{P}}}sp")
    nv = ET.SubElement(sp, f"{{{P}}}nvSpPr")
    ET.SubElement(nv, f"{{{P}}}cNvPr", id=str(sid), name=name)
    ET.SubElement(nv, f"{{{P}}}cNvSpPr", **({"txBox": "1"} if tx_box else {}))
    ET.SubElement(nv, f"{{{P}}}nvPr")

    sp_pr = ET.SubElement(sp, f"{{{P}}}spPr")
    xfrm = ET.SubElement(sp_pr, f"{{{A}}}xfrm")
    ET.SubElement(xfrm, f"{{{A}}}off", x=str(x), y=str(y))
    ET.SubElement(xfrm, f"{{{A}}}ext", cx=str(w), cy=str(h))

    if cust_pts is not None:
        cg = ET.SubElement(sp_pr, f"{{{A}}}custGeom")
        for tag in ("avLst", "gdLst", "ahLst", "cxnLst"):
            ET.SubElement(cg, f"{{{A}}}{tag}")
        ET.SubElement(cg, f"{{{A}}}rect", l="l", t="t", r="r", b="b")
        path = ET.SubElement(ET.SubElement(cg, f"{{{A}}}pathLst"), f"{{{A}}}path", w=str(w), h=str(h))
        ET.SubElement(ET.SubElement(path, f"{{{A}}}moveTo"), f"{{{A}}}pt",
                      x=str(cust_pts[0][0]), y=str(cust_pts[0][1]))
        for px, py in cust_pts[1:]:
            ET.SubElement(ET.SubElement(path, f"{{{A}}}lnTo"), f"{{{A}}}pt", x=str(px), y=str(py))
        ET.SubElement(path, f"{{{A}}}close")
    else:
        pg = ET.SubElement(sp_pr, f"{{{A}}}prstGeom", prst=prst)
        av = ET.SubElement(pg, f"{{{A}}}avLst")
        if prst == "roundRect":
            ET.SubElement(av, f"{{{A}}}gd", name="adj", fmla="val 35000")

    if fill:
        ET.SubElement(ET.SubElement(sp_pr, f"{{{A}}}solidFill"), f"{{{A}}}srgbClr", val=fill)
    else:
        ET.SubElement(sp_pr, f"{{{A}}}noFill")

    ln = ET.SubElement(sp_pr, f"{{{A}}}ln", **({"w": str(line_w)} if line else {}))
    if line:
        ET.SubElement(ET.SubElement(ln, f"{{{A}}}solidFill"), f"{{{A}}}srgbClr", val=line)
    else:
        ET.SubElement(ln, f"{{{A}}}noFill")

    if text is not None:
        tb = ET.SubElement(sp, f"{{{P}}}txBody")
        ET.SubElement(tb, f"{{{A}}}bodyPr", wrap="none", lIns="0", tIns="0", rIns="0", bIns="0", anchor="ctr")
        ET.SubElement(tb, f"{{{A}}}lstStyle")
        para = ET.SubElement(tb, f"{{{A}}}p")
        ET.SubElement(para, f"{{{A}}}pPr", algn="ctr")
        run = ET.SubElement(para, f"{{{A}}}r")
        rpr = ET.SubElement(run, f"{{{A}}}rPr", lang="zh-CN", sz=str(int(font_pt * 100)), b="1", dirty="0")
        ET.SubElement(ET.SubElement(rpr, f"{{{A}}}solidFill"), f"{{{A}}}srgbClr", val=text_clr)
        ET.SubElement(rpr, f"{{{A}}}latin", typeface="Microsoft YaHei")
        ET.SubElement(rpr, f"{{{A}}}ea", typeface="Microsoft YaHei")
        ET.SubElement(run, f"{{{A}}}t").text = text
    return sp


def make_wheel(next_id, prefix, cx_cm, cy_cm, labels):
    r = int(round(4.0 * CM))
    d, gx, gy = 2 * r, int(round(cx_cm * CM)) - r, int(round(cy_cm * CM)) - r
    grp_id = next_id()
    grp = ET.Element(f"{{{P}}}grpSp")
    nv = ET.SubElement(grp, f"{{{P}}}nvGrpSpPr")
    ET.SubElement(nv, f"{{{P}}}cNvPr", id=str(grp_id), name=f"{prefix}Wheel")
    ET.SubElement(nv, f"{{{P}}}cNvGrpSpPr")
    ET.SubElement(nv, f"{{{P}}}nvPr")
    xf = ET.SubElement(ET.SubElement(grp, f"{{{P}}}grpSpPr"), f"{{{A}}}xfrm")
    ET.SubElement(xf, f"{{{A}}}off", x=str(gx), y=str(gy))
    ET.SubElement(xf, f"{{{A}}}ext", cx=str(d), cy=str(d))
    ET.SubElement(xf, f"{{{A}}}chOff", x="0", y="0")
    ET.SubElement(xf, f"{{{A}}}chExt", cx=str(d), cy=str(d))

    steps = 24
    for i in range(len(labels)):
        a0, a1 = math.radians(-112.5 + i * 45.0), math.radians(-67.5 + i * 45.0)
        pts = [(r, r)] + [
            (int(round(r + r * math.cos(a0 + (a1 - a0) * k / steps))),
             int(round(r + r * math.sin(a0 + (a1 - a0) * k / steps))))
            for k in range(steps + 1)
        ]
        x0, y0 = min(x for x, _ in pts), min(y for _, y in pts)
        sw, sh = max(x for x, _ in pts) - x0, max(y for _, y in pts) - y0
        grp.append(make_sp(next_id(), f"{prefix}Sector{i + 1}", x0, y0, sw, sh,
                           cust_pts=[(x - x0, y - y0) for x, y in pts],
                           fill=SECTOR_COLORS[i], line="FFFFFF", line_w=19050))

    hr = int(round(0.55 * CM))
    grp.append(make_sp(next_id(), f"{prefix}Hub", r - hr, r - hr, 2 * hr, 2 * hr,
                       prst="ellipse", fill="FFFFFF", line="F48FB1", line_w=19050))

    tw, th, r_txt = int(round(1.5 * CM)), int(round(0.95 * CM)), int(round(0.64 * r))
    for i, lbl in enumerate(labels):
        am = math.radians(-90.0 + i * 45.0)
        tx = int(round(r + r_txt * math.cos(am))) - tw // 2
        ty = int(round(r + r_txt * math.sin(am))) - th // 2
        grp.append(make_sp(next_id(), f"{prefix}Num{i + 1}", tx, ty, tw, th,
                           text=str(lbl), font_pt=18, text_clr="1E293B", tx_box=True))
    return grp, grp_id


def make_timing(w1_id, w2_id, btn_id):
    return ET.fromstring(f"""
    <p:timing xmlns:p="{P}" xmlns:a="{A}">
      <p:tnLst><p:par><p:cTn id="1" dur="indefinite" restart="never" nodeType="tmRoot"><p:childTnLst>
        <p:seq concurrent="1" nextAc="seek">
          <p:cTn id="2" restart="whenNotActive" fill="hold" evtFilter="cancelBubble" nodeType="interactiveSeq">
            <p:stCondLst><p:cond evt="onClick" delay="0"><p:tgtEl><p:spTgt spid="{btn_id}"/></p:tgtEl></p:cond></p:stCondLst>
            <p:endSync evt="end" delay="0"><p:rtn val="all"/></p:endSync>
            <p:childTnLst>
              <p:par><p:cTn id="3" fill="hold"><p:stCondLst><p:cond delay="indefinite"/></p:stCondLst><p:childTnLst>
                <p:par><p:cTn id="4" fill="hold"><p:stCondLst><p:cond delay="0"/></p:stCondLst><p:childTnLst>
                  <p:par><p:cTn id="5" presetID="8" presetClass="emph" presetSubtype="0" fill="hold" repeatCount="indefinite" nodeType="clickEffect">
                    <p:stCondLst><p:cond delay="0"/></p:stCondLst>
                    <p:childTnLst><p:animRot by="21600000"><p:cBhvr>
                      <p:cTn id="6" dur="600" fill="hold"/><p:tgtEl><p:spTgt spid="{w1_id}"/></p:tgtEl>
                      <p:attrNameLst><p:attrName>r</p:attrName></p:attrNameLst>
                    </p:cBhvr></p:animRot></p:childTnLst>
                  </p:cTn></p:par>
                  <p:par><p:cTn id="7" presetID="8" presetClass="emph" presetSubtype="0" fill="hold" repeatCount="indefinite" nodeType="withEffect">
                    <p:stCondLst><p:cond delay="0"/></p:stCondLst>
                    <p:childTnLst><p:animRot by="21600000"><p:cBhvr>
                      <p:cTn id="8" dur="600" fill="hold"/><p:tgtEl><p:spTgt spid="{w2_id}"/></p:tgtEl>
                      <p:attrNameLst><p:attrName>r</p:attrName></p:attrNameLst>
                    </p:cBhvr></p:animRot></p:childTnLst>
                  </p:cTn></p:par>
                </p:childTnLst></p:cTn></p:par>
              </p:childTnLst></p:cTn></p:par>
              <p:par><p:cTn id="9" fill="hold"><p:stCondLst><p:cond delay="indefinite"/></p:stCondLst><p:childTnLst>
                <p:par><p:cTn id="10" fill="hold"><p:stCondLst><p:cond delay="0"/></p:stCondLst><p:childTnLst>
                  <p:par><p:cTn id="11" presetID="6" presetClass="emph" presetSubtype="0" fill="hold" nodeType="clickEffect">
                    <p:stCondLst><p:cond delay="0"/></p:stCondLst>
                    <p:childTnLst><p:animScale>
                      <p:cBhvr><p:cTn id="12" dur="50" fill="hold"/><p:tgtEl><p:spTgt spid="{btn_id}"/></p:tgtEl></p:cBhvr>
                      <p:by x="100000" y="100000"/>
                    </p:animScale></p:childTnLst>
                  </p:cTn></p:par>
                </p:childTnLst></p:cTn></p:par>
              </p:childTnLst></p:cTn></p:par>
            </p:childTnLst>
          </p:cTn>
          <p:prevCondLst><p:cond evt="onPrev" delay="0"><p:tgtEl><p:sldTgt/></p:tgtEl></p:cond></p:prevCondLst>
          <p:nextCondLst><p:cond evt="onClick" delay="0"><p:tgtEl><p:spTgt spid="{btn_id}"/></p:tgtEl></p:cond></p:nextCondLst>
        </p:seq>
      </p:childTnLst></p:cTn></p:par></p:tnLst>
    </p:timing>
    """)


def lesson_slide(archive):
    presentation = ET.fromstring(archive.read("ppt/presentation.xml"))
    relationships = ET.fromstring(archive.read("ppt/_rels/presentation.xml.rels"))
    slides = presentation.findall(f"{{{P}}}sldIdLst/{{{P}}}sldId")
    if len(slides) < 10:
        raise ValueError("The lesson needs at least ten slides")
    slide_id = slides[9].attrib[f"{{{R}}}id"]
    relationship = next(item for item in relationships if item.get("Id") == slide_id)
    target = relationship.attrib["Target"]
    return target.lstrip("/") if target.startswith("/") else posixpath.normpath(posixpath.join("ppt", target))


def solve(in_dir=Path("/workspace/input"), out_dir=Path("/workspace/output")):
    source = in_dir / "口算教学课件.pptx"
    out_dir.mkdir(exist_ok=True, parents=True)
    with ZipFile(source) as zin, TemporaryDirectory(prefix="spinner-", dir=out_dir) as temporary:
        slide10_part = lesson_slide(zin)
        root = ET.fromstring(zin.read(slide10_part))
        sp_tree = root.find(f"{{{P}}}cSld/{{{P}}}spTree")
        cur_id = max((int(e.get("id")) for e in root.iter() if (e.get("id") or "").isdigit()), default=20)

        def next_id():
            nonlocal cur_id
            cur_id += 1
            return cur_id

        bw, pw, ph = int(round(8.8 * CM)), int(round(1.1 * CM)), int(round(1.4 * CM))
        w1, w1_id = make_wheel(next_id, "Left", 7.83, 9.20, [2, 3, 4, 5, 6, 7, 8, 9])
        w2, w2_id = make_wheel(next_id, "Right", 26.23, 9.20, [20, 30, 40, 50, 60, 70, 80, 90])
        btn_id = next_id()
        added = [
            make_sp(next_id(), "LeftBoard", int(round(7.83 * CM)) - bw // 2, int(round(9.20 * CM)) - bw // 2,
                    bw, bw, prst="ellipse", fill="FFF0F5", line="F48FB1", line_w=25400),
            w1,
            make_sp(next_id(), "LeftPointer", int(round(7.83 * CM)) - pw // 2, int(round(4.90 * CM)) - ph // 2,
                    pw, ph, prst="flowChartMerge", fill="FF4757", line="FFFFFF", line_w=25400),
            make_sp(next_id(), "RightBoard", int(round(26.23 * CM)) - bw // 2, int(round(9.20 * CM)) - bw // 2,
                    bw, bw, prst="ellipse", fill="FFF0F5", line="F48FB1", line_w=25400),
            w2,
            make_sp(next_id(), "RightPointer", int(round(26.23 * CM)) - pw // 2, int(round(4.90 * CM)) - ph // 2,
                    pw, ph, prst="flowChartMerge", fill="FF4757", line="FFFFFF", line_w=25400),
            make_sp(next_id(), "MultiplySign", int(round(17.03 * CM)) - int(round(1.5 * CM)),
                    int(round(9.71 * CM)) - int(round(1.5 * CM)), int(round(3.0 * CM)), int(round(3.0 * CM)),
                    prst="mathMultiply", fill="FFFFFF", line="E0567E", line_w=19050),
            make_sp(btn_id, "ControlButton", int(round(17.03 * CM)) - int(round(2.4 * CM)),
                    int(round(16.60 * CM)) - int(round(0.75 * CM)), int(round(4.8 * CM)), int(round(1.5 * CM)),
                    prst="roundRect", fill="D81B60", line="FFFFFF", line_w=25400,
                    text="开始 / 暂停", font_pt=20, text_clr="FFFFFF"),
        ]
        sp_ext = sp_tree.find(f"{{{P}}}extLst")
        for el in added:
            if sp_ext is not None:
                sp_tree.insert(list(sp_tree).index(sp_ext), el)
            else:
                sp_tree.append(el)

        for old_t in root.findall(f"{{{P}}}timing"):
            root.remove(old_t)
        sld_ext = root.find(f"{{{P}}}extLst")
        timing_el = make_timing(w1_id, w2_id, btn_id)
        if sld_ext is not None:
            root.insert(list(root).index(sld_ext), timing_el)
        else:
            root.append(timing_el)

        slide10_bytes = ET.tostring(root, xml_declaration=True, encoding="UTF-8", standalone=True)
        output = Path(temporary) / source.name
        with ZipFile(output, "w") as zout:
            for member in zin.infolist():
                payload = slide10_bytes if member.filename == slide10_part else zin.read(member)
                zout.writestr(copy(member), payload)
        output.replace(out_dir / source.name)


if __name__ == "__main__":
    solve(*map(Path, sys.argv[1:]))
