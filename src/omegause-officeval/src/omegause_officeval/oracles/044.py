"""Link the contents slide and embed the released voyage clip with click-to-play timing."""

import os
import posixpath
import subprocess
import sys
import zipfile

from lxml import etree

P_NS = "http://schemas.openxmlformats.org/presentationml/2006/main"
A_NS = "http://schemas.openxmlformats.org/drawingml/2006/main"
R_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
P14_NS = "http://schemas.microsoft.com/office/powerpoint/2010/main"
CT_NS = "http://schemas.openxmlformats.org/package/2006/content-types"
PR_NS = "http://schemas.openxmlformats.org/package/2006/relationships"
NS = {"p": P_NS, "a": A_NS, "r": R_NS, "p14": P14_NS}

REL_SLIDE = f"{R_NS}/slide"
REL_VIDEO = f"{R_NS}/video"
REL_IMAGE = f"{R_NS}/image"
REL_MEDIA = "http://schemas.microsoft.com/office/2007/relationships/media"


def extract_poster_png(mp4_path: str) -> bytes:
    return subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-i",
            mp4_path,
            "-frames:v",
            "1",
            "-f",
            "image2pipe",
            "-vcodec",
            "png",
            "pipe:1",
        ],
        capture_output=True,
        check=True,
    ).stdout


def add_rel(rels_root: etree._Element, rel_type: str, target: str) -> str:
    used = {el.get("Id") for el in rels_root}
    idx = 1
    while f"rId{idx}" in used:
        idx += 1
    rid = f"rId{idx}"
    etree.SubElement(
        rels_root, f"{{{PR_NS}}}Relationship", Id=rid, Type=rel_type, Target=target
    )
    return rid


def make_textbox(
    sp_id: int,
    name: str,
    x: int,
    y: int,
    cx: int,
    cy: int,
    text: str,
    font: str,
    sz: str,
    hlink_rid: str = "",
) -> etree._Element:
    hl = (
        f'<a:hlinkClick r:id="{hlink_rid}" action="ppaction://hlinksldjump"/>'
        if hlink_rid
        else ""
    )
    u_attr = ' u="none"' if hlink_rid else ""
    return etree.fromstring(
        f"""<p:sp xmlns:p="{P_NS}" xmlns:a="{A_NS}" xmlns:r="{R_NS}">
      <p:nvSpPr>
        <p:cNvPr id="{sp_id}" name="{name}">{hl}</p:cNvPr>
        <p:cNvSpPr txBox="1"/><p:nvPr/>
      </p:nvSpPr>
      <p:spPr>
        <a:xfrm><a:off x="{x}" y="{y}"/><a:ext cx="{cx}" cy="{cy}"/></a:xfrm>
        <a:prstGeom prst="rect"><a:avLst/></a:prstGeom><a:noFill/>
      </p:spPr>
      <p:txBody>
        <a:bodyPr wrap="square" rtlCol="0" anchor="ctr"><a:noAutofit/></a:bodyPr>
        <a:lstStyle/>
        <a:p>
          <a:pPr algn="ctr"/>
          <a:r>
            <a:rPr lang="zh-CN" altLang="en-US" sz="{sz}" b="0"{u_attr} dirty="0">
              <a:solidFill><a:srgbClr val="FFFFFF"/></a:solidFill>
              <a:latin typeface="{font}"/><a:ea typeface="{font}"/>{hl}
            </a:rPr>
            <a:t>{text}</a:t>
          </a:r>
        </a:p>
      </p:txBody>
    </p:sp>""".encode("utf-8")
    )


def solve(in_dir: str = "/workspace/input", out_dir: str = "/workspace/output") -> None:
    os.makedirs(out_dir, exist_ok=True)
    pptx_name = next(
        f
        for f in sorted(os.listdir(in_dir))
        if f.lower().endswith(".pptx") and not f.startswith("~$")
    )
    mp4_name = next(f for f in sorted(os.listdir(in_dir)) if f.lower().endswith(".mp4"))
    in_pptx = os.path.join(in_dir, pptx_name)
    in_mp4 = os.path.join(in_dir, mp4_name)
    out_pptx = os.path.join(out_dir, pptx_name)

    with open(in_mp4, "rb") as f:
        mp4_bytes = f.read()
    poster_bytes = extract_poster_png(in_mp4)
    to_bytes = lambda root: etree.tostring(
        root, xml_declaration=True, encoding="UTF-8", standalone=True
    )

    with zipfile.ZipFile(in_pptx, "r") as zin:
        names = set(zin.namelist())
        pres = etree.fromstring(zin.read("ppt/presentation.xml"))
        prels = etree.fromstring(zin.read("ppt/_rels/presentation.xml.rels"))
        rmap = {
            r.get("Id"): (
                r.get("Target").lstrip("/")
                if r.get("Target", "").startswith("/")
                else posixpath.normpath(posixpath.join("ppt", r.get("Target", "")))
            )
            for r in prels
        }
        slides = [
            rmap[s.get(f"{{{R_NS}}}id")] for s in pres.findall("p:sldIdLst/p:sldId", NS)
        ]
        rels_path = lambda p: (
            f"{posixpath.dirname(p)}/_rels/{posixpath.basename(p)}.rels"
        )
        load_rels = lambda rp: (
            etree.fromstring(zin.read(rp))
            if rp in names
            else etree.Element(f"{{{PR_NS}}}Relationships")
        )

        # 1. Slide 8: remove original 5 text boxes, add centered title + 3 linked chapter entries
        s8_part, s8_rels_part = slides[7], rels_path(slides[7])
        s8 = etree.fromstring(zin.read(s8_part))
        s8_rels = load_rels(s8_rels_part)
        s8_tree = s8.find(".//p:cSld/p:spTree", NS)
        navy_cx = 6446520
        for el in list(s8_tree):
            if not isinstance(el.tag, str) or etree.QName(el).localname not in (
                "sp",
                "pic",
                "graphicFrame",
                "cxnSp",
                "grpSp",
            ):
                continue
            txt = "".join(
                ("".join(t.text or "" for t in el.iter(f"{{{A_NS}}}t"))).split()
            )
            if txt and txt != "01":
                s8_tree.remove(el)
            elif not txt and etree.QName(el).localname == "sp":
                off, ext = (
                    el.find(".//a:xfrm/a:off", NS),
                    el.find(".//a:xfrm/a:ext", NS),
                )
                if (
                    off is not None
                    and ext is not None
                    and off.get("x") == "0"
                    and off.get("y") == "0"
                ):
                    navy_cx = int(ext.get("cx"))

        next_id = (
            max(
                (
                    int(e.get("id"))
                    for e in s8.xpath(".//*[@id]")
                    if e.get("id", "").isdigit()
                ),
                default=10,
            )
            + 1
        )
        box_w = 5000000
        box_x = (navy_cx - box_w) // 2
        s8_tree.append(
            make_textbox(
                next_id,
                "Catalog Title",
                box_x,
                648000,
                box_w,
                1440000,
                "目录",
                "宋体",
                "9600",
            )
        )
        chapters = [
            ("第一篇 探索！", 10, 2664000),
            ("第二篇 讨论", 16, 3888000),
            ("第三篇 作业", 21, 5112000),
        ]
        for idx, (label, target_pno, y_pos) in enumerate(chapters, start=1):
            rel_t = posixpath.relpath(
                slides[target_pno - 1], posixpath.dirname(s8_part)
            )
            rid = add_rel(s8_rels, REL_SLIDE, rel_t)
            s8_tree.append(
                make_textbox(
                    next_id + idx,
                    f"Catalog Entry {idx}",
                    box_x,
                    y_pos,
                    box_w,
                    792000,
                    label,
                    "仿宋",
                    "4400",
                    rid,
                )
            )

        # 2. Slide 9: overlay embedded MP4 on left illustration with click trigger & showWhenStopped="0"
        s9_part, s9_rels_part = slides[8], rels_path(slides[8])
        s9 = etree.fromstring(zin.read(s9_part))
        s9_rels = load_rels(s9_rels_part)
        s9_tree = s9.find(".//p:cSld/p:spTree", NS)
        illus = s9_tree.find("p:pic", NS)
        vx, vy = (
            illus.find(".//a:xfrm/a:off", NS).get("x"),
            illus.find(".//a:xfrm/a:off", NS).get("y"),
        )
        vcx, vcy = (
            illus.find(".//a:xfrm/a:ext", NS).get("cx"),
            illus.find(".//a:xfrm/a:ext", NS).get("cy"),
        )

        mp4_part = "ppt/media/voyage_720x960.mp4"
        poster_part = "ppt/media/voyage_poster.png"
        rid_video = add_rel(
            s9_rels, REL_VIDEO, posixpath.relpath(mp4_part, posixpath.dirname(s9_part))
        )
        rid_media = add_rel(
            s9_rels, REL_MEDIA, posixpath.relpath(mp4_part, posixpath.dirname(s9_part))
        )
        rid_poster = add_rel(
            s9_rels,
            REL_IMAGE,
            posixpath.relpath(poster_part, posixpath.dirname(s9_part)),
        )
        vid_id = str(
            max(
                (
                    int(e.get("id"))
                    for e in s9.xpath(".//*[@id]")
                    if e.get("id", "").isdigit()
                ),
                default=20,
            )
            + 1
        )

        s9_tree.append(
            etree.fromstring(
                f"""<p:pic xmlns:p="{P_NS}" xmlns:a="{A_NS}" xmlns:r="{R_NS}" xmlns:p14="{P14_NS}">
          <p:nvPicPr>
            <p:cNvPr id="{vid_id}" name="Voyage Video"><a:hlinkClick r:id="" action="ppaction://media"/></p:cNvPr>
            <p:cNvPicPr preferRelativeResize="0"/>
            <p:nvPr>
              <a:videoFile r:link="{rid_video}"/>
              <p:extLst><p:ext uri="{{DAA4B4D4-6D71-4841-9C94-3DE7FCFB9230}}"><p14:media r:embed="{rid_media}"/></p:ext></p:extLst>
            </p:nvPr>
          </p:nvPicPr>
          <p:blipFill><a:blip r:embed="{rid_poster}"/><a:stretch><a:fillRect/></a:stretch></p:blipFill>
          <p:spPr>
            <a:xfrm><a:off x="{vx}" y="{vy}"/><a:ext cx="{vcx}" cy="{vcy}"/></a:xfrm>
            <a:prstGeom prst="rect"><a:avLst/></a:prstGeom>
          </p:spPr>
        </p:pic>""".encode("utf-8")
            )
        )

        timing_el = etree.fromstring(
            f"""<p:timing xmlns:p="{P_NS}">
          <p:tnLst><p:par><p:cTn id="1" dur="indefinite" restart="never" nodeType="tmRoot"><p:childTnLst>
            <p:seq concurrent="1" nextAc="seek">
              <p:cTn id="2" dur="indefinite" nodeType="mainSeq"><p:childTnLst/></p:cTn>
              <p:prevCondLst><p:cond evt="onPrev" delay="0"><p:tgtEl><p:sldTgt/></p:tgtEl></p:cond></p:prevCondLst>
              <p:nextCondLst><p:cond evt="onNext" delay="0"><p:tgtEl><p:sldTgt/></p:tgtEl></p:cond></p:nextCondLst>
            </p:seq>
            <p:video>
              <p:cMediaNode vol="80000" showWhenStopped="0">
                <p:cTn id="3" fill="hold" display="0"><p:stCondLst><p:cond delay="indefinite"/></p:stCondLst></p:cTn>
                <p:tgtEl><p:spTgt spid="{vid_id}"/></p:tgtEl>
              </p:cMediaNode>
            </p:video>
            <p:seq concurrent="1" nextAc="seek">
              <p:cTn id="4" restart="whenNotActive" fill="hold" evtFilter="cancelBubble" nodeType="interactiveSeq">
                <p:stCondLst><p:cond evt="onClick" delay="0"><p:tgtEl><p:spTgt spid="{vid_id}"/></p:tgtEl></p:cond></p:stCondLst>
                <p:endSync evt="end" delay="0"><p:rtn val="all"/></p:endSync>
                <p:childTnLst><p:par><p:cTn id="5" fill="hold">
                  <p:stCondLst><p:cond delay="0"/></p:stCondLst>
                  <p:childTnLst><p:par><p:cTn id="6" fill="hold">
                    <p:stCondLst><p:cond delay="0"/></p:stCondLst>
                    <p:childTnLst><p:par><p:cTn id="7" presetID="2" presetClass="mediacall" presetSubtype="0" fill="hold" nodeType="clickEffect">
                      <p:stCondLst><p:cond delay="0"/></p:stCondLst>
                      <p:childTnLst><p:cmd type="call" cmd="togglePause"><p:cBhvr>
                        <p:cTn id="8" dur="1" fill="hold"/><p:tgtEl><p:spTgt spid="{vid_id}"/></p:tgtEl>
                      </p:cBhvr></p:cmd></p:childTnLst>
                    </p:cTn></p:par></p:childTnLst>
                  </p:cTn></p:par></p:childTnLst>
                </p:cTn></p:par></p:childTnLst>
              </p:cTn>
              <p:nextCondLst><p:cond evt="onClick" delay="0"><p:tgtEl><p:spTgt spid="{vid_id}"/></p:tgtEl></p:cond></p:nextCondLst>
            </p:seq>
          </p:childTnLst></p:cTn></p:par></p:tnLst>
        </p:timing>""".encode("utf-8")
        )
        old_tm = s9.find("p:timing", NS)
        if old_tm is not None:
            s9.remove(old_tm)
        ext_lst = s9.find("p:extLst", NS)
        s9.insert(
            list(s9).index(ext_lst), timing_el
        ) if ext_lst is not None else s9.append(timing_el)

        # 3. Declare mp4/png content types and write package preserving all other parts byte-for-byte
        ct = etree.fromstring(zin.read("[Content_Types].xml"))
        exts = {
            (e.get("Extension") or "").lower()
            for e in ct.findall(f"{{{CT_NS}}}Default")
        }
        if "mp4" not in exts:
            etree.SubElement(
                ct, f"{{{CT_NS}}}Default", Extension="mp4", ContentType="video/mp4"
            )
        if "png" not in exts:
            etree.SubElement(
                ct, f"{{{CT_NS}}}Default", Extension="png", ContentType="image/png"
            )

        updates = {
            "[Content_Types].xml": to_bytes(ct),
            s8_part: to_bytes(s8),
            s8_rels_part: to_bytes(s8_rels),
            s9_part: to_bytes(s9),
            s9_rels_part: to_bytes(s9_rels),
            mp4_part: mp4_bytes,
            poster_part: poster_bytes,
        }
        written = set()
        with zipfile.ZipFile(out_pptx, "w", zipfile.ZIP_DEFLATED) as zout:
            for name in zin.namelist():
                if not name.endswith("/"):
                    zout.writestr(
                        name, updates[name] if name in updates else zin.read(name)
                    )
                    written.add(name)
            for name, data in updates.items():
                if name not in written:
                    ctype = (
                        zipfile.ZIP_STORED
                        if name.endswith(".mp4")
                        else zipfile.ZIP_DEFLATED
                    )
                    zout.writestr(name, data, compress_type=ctype)


if __name__ == "__main__":
    solve(
        sys.argv[1] if len(sys.argv) > 1 else "/workspace/input",
        sys.argv[2] if len(sys.argv) > 2 else "/workspace/output",
    )
