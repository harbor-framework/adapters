"""Embed the three supplied toothbrush videos and update the product presentation."""

import os
import posixpath
import subprocess
import sys
import tempfile
import zipfile
from lxml import etree

P_NS = "http://schemas.openxmlformats.org/presentationml/2006/main"
A_NS = "http://schemas.openxmlformats.org/drawingml/2006/main"
R_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
CT_NS = "http://schemas.openxmlformats.org/package/2006/content-types"
REL_NS = "http://schemas.openxmlformats.org/package/2006/relationships"
APP_NS = "http://schemas.openxmlformats.org/officeDocument/2006/extended-properties"
NS = {"p": P_NS, "a": A_NS, "r": R_NS}


def xml_bytes(root):
    return etree.tostring(root, xml_declaration=True, encoding="UTF-8", standalone=True)


def resolve_part(base_dir, target):
    target = target.replace("\\", "/")
    return target.lstrip("/") if target.startswith("/") else posixpath.normpath(posixpath.join(base_dir, target))


def extract_poster(mp4_path, tmp_dir, idx):
    out_png = os.path.join(tmp_dir, f"poster_{idx}.png")
    for ss in ("0.5", "0"):
        try:
            subprocess.run(
                ["ffmpeg", "-y", "-ss", ss, "-i", mp4_path, "-frames:v", "1", out_png],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True,
            )
            if os.path.exists(out_png) and os.path.getsize(out_png) > 0:
                with open(out_png, "rb") as f:
                    return f.read()
        except Exception:
            pass
    import cv2
    cap = cv2.VideoCapture(mp4_path)
    cap.set(cv2.CAP_PROP_POS_MSEC, 500)
    ok, frame = cap.read()
    if not ok:
        cap.set(cv2.CAP_PROP_POS_MSEC, 0)
        ok, frame = cap.read()
    cap.release()
    if not ok or frame is None:
        raise ValueError(f"Could not decode a poster frame from {mp4_path}")
    encoded, png = cv2.imencode(".png", frame)
    if not encoded:
        raise ValueError(f"Could not encode a poster frame from {mp4_path}")
    return png.tobytes()


def make_round_rect(sp_id, name, x, y, cx, cy, fill_hex, adj=11000, line_hex=None):
    ln_xml = (f'<a:ln w="12700"><a:solidFill><a:srgbClr val="{line_hex}"/></a:solidFill></a:ln>'
              if line_hex else "<a:ln><a:noFill/></a:ln>")
    return etree.fromstring(
        f'<p:sp xmlns:p="{P_NS}" xmlns:a="{A_NS}">'
        f'<p:nvSpPr><p:cNvPr id="{sp_id}" name="{name}"/><p:cNvSpPr/><p:nvPr/></p:nvSpPr>'
        f'<p:spPr><a:xfrm><a:off x="{x}" y="{y}"/><a:ext cx="{cx}" cy="{cy}"/></a:xfrm>'
        f'<a:prstGeom prst="roundRect"><a:avLst><a:gd name="adj" fmla="val {adj}"/></a:avLst></a:prstGeom>'
        f'<a:solidFill><a:srgbClr val="{fill_hex}"/></a:solidFill>{ln_xml}</p:spPr></p:sp>'
    )


def make_video_pic(sp_id, name, x, y, cx, cy, rid_link, rid_media, rid_poster):
    p14_ns = "http://schemas.microsoft.com/office/powerpoint/2010/main"
    return etree.fromstring(
        f'<p:pic xmlns:p="{P_NS}" xmlns:a="{A_NS}" xmlns:r="{R_NS}" xmlns:p14="{p14_ns}">'
        f'<p:nvPicPr><p:cNvPr id="{sp_id}" name="{name}"><a:hlinkClick r:id="" action="ppaction://media"/></p:cNvPr>'
        f'<p:cNvPicPr><a:picLocks noChangeAspect="1"/></p:cNvPicPr>'
        f'<p:nvPr><a:videoFile r:link="{rid_link}"/><p:extLst>'
        f'<p:ext uri="{{DAA4B4D4-6D71-4841-9C94-3DE7FCFB9230}}"><p14:media r:embed="{rid_media}"/></p:ext>'
        f'</p:extLst></p:nvPr></p:nvPicPr>'
        f'<p:blipFill><a:blip r:embed="{rid_poster}"/><a:stretch><a:fillRect/></a:stretch></p:blipFill>'
        f'<p:spPr><a:xfrm><a:off x="{x}" y="{y}"/><a:ext cx="{cx}" cy="{cy}"/></a:xfrm>'
        f'<a:prstGeom prst="roundRect"><a:avLst><a:gd name="adj" fmla="val 9500"/></a:avLst></a:prstGeom></p:spPr></p:pic>'
    )


def build_timing(spids):
    steps, mnodes, blds = [], [], []
    for i, spid in enumerate(spids):
        b, delay, ntype = 10 + i * 10, i * 6500, ("clickEffect" if i == 0 else "withEffect")
        steps.append(
            f'<p:par><p:cTn id="{b}" fill="hold"><p:stCondLst><p:cond delay="{delay}"/></p:stCondLst><p:childTnLst>'
            f'<p:par><p:cTn id="{b+1}" presetID="10" presetClass="entr" presetSubtype="0" fill="hold" grpId="0" nodeType="{ntype}">'
            f'<p:stCondLst><p:cond delay="0"/></p:stCondLst><p:childTnLst>'
            f'<p:set><p:cBhvr><p:cTn id="{b+2}" dur="1" fill="hold"><p:stCondLst><p:cond delay="0"/></p:stCondLst></p:cTn>'
            f'<p:tgtEl><p:spTgt spid="{spid}"/></p:tgtEl><p:attrNameLst><p:attrName>style.visibility</p:attrName></p:attrNameLst>'
            f'</p:cBhvr><p:to><p:strVal val="visible"/></p:to></p:set>'
            f'<p:animEffect transition="in" filter="fade"><p:cBhvr><p:cTn id="{b+3}" dur="400"/>'
            f'<p:tgtEl><p:spTgt spid="{spid}"/></p:tgtEl></p:cBhvr></p:animEffect></p:childTnLst></p:cTn></p:par>'
            f'<p:par><p:cTn id="{b+4}" presetID="1" presetClass="mediacall" presetSubtype="0" fill="hold" nodeType="withEffect">'
            f'<p:stCondLst><p:cond delay="400"/></p:stCondLst><p:childTnLst>'
            f'<p:cmd type="call" cmd="playFrom(0.0)"><p:cBhvr><p:cTn id="{b+5}" dur="1" fill="hold"/>'
            f'<p:tgtEl><p:spTgt spid="{spid}"/></p:tgtEl></p:cBhvr></p:cmd></p:childTnLst></p:cTn></p:par>'
            f'</p:childTnLst></p:cTn></p:par>'
        )
        mnodes.append(
            f'<p:video><p:cMediaNode vol="80000"><p:cTn id="{50+i}" fill="hold" display="0">'
            f'<p:stCondLst><p:cond delay="indefinite"/></p:stCondLst></p:cTn>'
            f'<p:tgtEl><p:spTgt spid="{spid}"/></p:tgtEl></p:cMediaNode></p:video>'
        )
        blds.append(f'<p:bldP spid="{spid}" grpId="0"/>')
    return etree.fromstring(
        f'<p:timing xmlns:p="{P_NS}"><p:tnLst><p:par><p:cTn id="1" dur="indefinite" restart="never" nodeType="tmRoot">'
        f'<p:childTnLst><p:seq concurrent="1" nextAc="seek"><p:cTn id="2" dur="indefinite" nodeType="mainSeq">'
        f'<p:childTnLst><p:par><p:cTn id="3" fill="hold"><p:stCondLst><p:cond delay="indefinite"/></p:stCondLst>'
        f'<p:childTnLst>{"".join(steps)}</p:childTnLst></p:cTn></p:par></p:childTnLst></p:cTn>'
        f'<p:prevCondLst><p:cond evt="onPrev" delay="0"><p:tgtEl><p:sldTgt/></p:tgtEl></p:cond></p:prevCondLst>'
        f'<p:nextCondLst><p:cond evt="onNext" delay="0"><p:tgtEl><p:sldTgt/></p:tgtEl></p:cond></p:nextCondLst>'
        f'</p:seq>{"".join(mnodes)}</p:childTnLst></p:cTn></p:par></p:tnLst><p:bldLst>{"".join(blds)}</p:bldLst></p:timing>'
    )


def main():
    in_dir = sys.argv[1] if len(sys.argv) > 1 else "/workspace/input"
    out_dir = sys.argv[2] if len(sys.argv) > 2 else "/workspace/output"
    os.makedirs(out_dir, exist_ok=True)
    pptx_name = "海岚清齿声波护理品牌汇报.pptx"
    in_pptx = os.path.join(in_dir, pptx_name)
    if not os.path.exists(in_pptx):
        pptx_name = sorted(f for f in os.listdir(in_dir) if f.lower().endswith(".pptx") and not f.startswith("~$"))[0]
        in_pptx = os.path.join(in_dir, pptx_name)

    with zipfile.ZipFile(in_pptx, "r") as zf:
        entries = {name: zf.read(name) for name in zf.namelist()}

    pres = etree.fromstring(entries["ppt/presentation.xml"])
    pres_rels = etree.fromstring(entries["ppt/_rels/presentation.xml.rels"])
    rmap = {r.get("Id"): resolve_part("ppt", r.get("Target")) for r in pres_rels}
    sld_id_lst = pres.find("p:sldIdLst", NS)
    orig_slides = [rmap[el.get(f"{{{R_NS}}}id")] for el in sld_id_lst]

    for idx0, (nx, ny, wt, ht) in {8: (5580000, 432000, 6336000, None),
                                   11: (594360, 1044000, None, 5040000),
                                   13: (5580000, 360000, 6336000, None)}.items():
        root = etree.fromstring(entries[orig_slides[idx0]])
        pics = [(int(e.get("cx")) * int(e.get("cy")), o, e)
                for p in root.findall(".//p:pic", NS)
                for o, e in [(p.find("p:spPr/a:xfrm/a:off", NS), p.find("p:spPr/a:xfrm/a:ext", NS))]
                if o is not None and e is not None]
        if pics:
            _, off, ext = max(pics, key=lambda item: item[0])
            cx0, cy0 = int(ext.get("cx")), int(ext.get("cy"))
            off.set("x", str(nx))
            off.set("y", str(ny))
            ext.set("cx", str(wt if wt else round(ht * cx0 / cy0)))
            ext.set("cy", str(ht if ht else round(wt * cy0 / cx0)))
            entries[orig_slides[idx0]] = xml_bytes(root)

    k = 17
    while f"ppt/slides/slide{k}.xml" in entries:
        k += 1
    new_slide_part = f"ppt/slides/slide{k}.xml"
    new_rels_part = f"ppt/slides/_rels/slide{k}.xml.rels"
    new_root = etree.fromstring(entries[orig_slides[14]])
    csld = new_root.find("p:cSld", NS)
    old_bg = csld.find("p:bg", NS)
    if old_bg is not None:
        csld.remove(old_bg)
    csld.insert(0, etree.fromstring(
        f'<p:bg xmlns:p="{P_NS}" xmlns:a="{A_NS}"><p:bgPr><a:gradFill flip="none" rotWithShape="1">'
        f'<a:gsLst><a:gs pos="0"><a:srgbClr val="DFF3FF"/></a:gs><a:gs pos="40000"><a:srgbClr val="EAF8FF"/></a:gs>'
        f'<a:gs pos="100000"><a:srgbClr val="FFFFFF"/></a:gs></a:gsLst>'
        f'<a:lin ang="5400000" scaled="1"/></a:gradFill><a:effectLst/></p:bgPr></p:bg>'
    ))

    sp_tree = csld.find("p:spTree", NS)
    for el in list(sp_tree):
        if etree.QName(el).localname in ("nvGrpSpPr", "grpSpPr"):
            continue
        off, ext = el.find(".//a:xfrm/a:off", NS), el.find(".//a:xfrm/a:ext", NS)
        txt = "".join("".join((t.text or "").split()) for t in el.findall(".//a:t", NS))
        keep_line = off is not None and ext is not None and int(off.get("y", "0")) > 6300000 and int(ext.get("cy", "1")) == 0
        keep_brand = "海岚清齿" in txt and "HAILANCARE" in txt.upper()
        keep_pn = off is not None and int(off.get("x", "0")) >= 9000000 and int(off.get("y", "0")) >= 6000000 and txt.isdigit()
        if not (keep_line or keep_brand or keep_pn):
            sp_tree.remove(el)

    s15_rels = etree.fromstring(entries[f"ppt/slides/_rels/{posixpath.basename(orig_slides[14])}.rels"])
    new_rels = etree.Element(f"{{{REL_NS}}}Relationships")
    for rel in s15_rels:
        if (rel.get("Type") or "").endswith("/slideLayout"):
            cp = etree.SubElement(new_rels, f"{{{REL_NS}}}Relationship", attrib=dict(rel.attrib))
            cp.set("Id", "rId1")
            break

    vid_names = [
        "electric_toothbrush_vertical_01_clean_360x720.mp4",
        "electric_toothbrush_vertical_02_timer_360x720.mp4",
        "electric_toothbrush_vertical_03_gumcare_360x720.mp4",
    ]
    vid_spids = ["201", "202", "203"]
    with tempfile.TemporaryDirectory() as tmp_dir:
        for i, (vname, vspid) in enumerate(zip(vid_names, vid_spids)):
            vpath = os.path.join(in_dir, vname)
            with open(vpath, "rb") as vf:
                entries[f"ppt/media/toothbrush_vid_{i+1}.mp4"] = vf.read()
            entries[f"ppt/media/toothbrush_poster_{i+1}.png"] = extract_poster(vpath, tmp_dir, i + 1)
            rl, rm, rp = f"rIdVLink{i+1}", f"rIdVMedia{i+1}", f"rIdVPoster{i+1}"
            etree.SubElement(new_rels, f"{{{REL_NS}}}Relationship", Id=rl,
                             Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/video",
                             Target=f"../media/toothbrush_vid_{i+1}.mp4")
            etree.SubElement(new_rels, f"{{{REL_NS}}}Relationship", Id=rm,
                             Type="http://schemas.microsoft.com/office/2007/relationships/media",
                             Target=f"../media/toothbrush_vid_{i+1}.mp4")
            etree.SubElement(new_rels, f"{{{REL_NS}}}Relationship", Id=rp,
                             Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/image",
                             Target=f"../media/toothbrush_poster_{i+1}.png")

            fx, fy, fcx, fcy, sid = [894000, 4674000, 8454000][i], 576000, 2844000, 5472000, 110 + i * 10
            for j, (bx, by, bcx, bcy) in enumerate([
                (fx - 28800, fy + 900000, 36000, 252000),
                (fx - 28800, fy + 1296000, 36000, 432000),
                (fx - 28800, fy + 1836000, 36000, 432000),
                (fx + fcx - 7200, fy + 1440000, 36000, 576000),
            ]):
                sp_tree.append(make_round_rect(sid + j, f"PhoneKey_{i+1}_{j+1}", bx, by, bcx, bcy, "181B20", 45000))
            sp_tree.append(make_round_rect(sid + 4, f"PhoneBody_{i+1}", fx, fy, fcx, fcy, "111317", 11000, "2E333B"))
            sp_tree.append(make_video_pic(vspid, f"Video_{i+1}", fx + 108000, fy + 108000, 2628000, 5256000, rl, rm, rp))
            sp_tree.append(make_round_rect(sid + 5, f"PhoneNotch_{i+1}", fx + 1062000, fy + 150000, 720000, 108000, "0B0D10", 50000))

    for tag in ("p:transition", "p:timing"):
        old = new_root.find(tag, NS)
        if old is not None:
            new_root.remove(old)
    ext_lst = new_root.find("p:extLst", NS)
    timing_el = build_timing(vid_spids)
    if ext_lst is not None:
        new_root.insert(list(new_root).index(ext_lst), timing_el)
    else:
        new_root.append(timing_el)

    entries[new_slide_part] = xml_bytes(new_root)
    entries[new_rels_part] = xml_bytes(new_rels)

    final_slides = orig_slides[:-1] + [new_slide_part] + [orig_slides[-1]]
    page_no = 0
    for part in final_slides:
        sroot = etree.fromstring(entries[part])
        stree = sroot.find("p:cSld/p:spTree", NS)
        full_txt = "".join("".join((t.text or "").split()) for t in sroot.findall(".//a:t", NS))
        is_new = part == new_slide_part
        skip_pn = (not is_new) and (
            "感谢观看" in full_txt
            or ("声波护理品牌汇报" in full_txt and "智能口腔护理产品策划案" in full_txt)
            or ("目录" in full_txt and "品牌概览" in full_txt and "发展路径" in full_txt)
            or "ORALCAREBRAND" in full_txt.upper()
        )
        pn_sp = None
        for sp in list(stree):
            off = sp.find(".//a:xfrm/a:off", NS)
            stxt = "".join("".join((t.text or "").split()) for t in sp.findall(".//a:t", NS))
            if off is not None and int(off.get("x", "0")) >= 9000000 and int(off.get("y", "0")) >= 6000000 and stxt.isdigit():
                pn_sp = sp
                break
        if skip_pn and pn_sp is not None:
            stree.remove(pn_sp)
        elif not skip_pn and pn_sp is not None:
            page_no += 1
            runs = [r for r in pn_sp.findall(".//a:r", NS) if r.find("a:t", NS) is not None]
            if is_new and runs:
                p = runs[0].getparent()
                ppr = p.find("a:pPr", NS)
                if ppr is None:
                    ppr = etree.Element(f"{{{A_NS}}}pPr")
                    p.insert(0, ppr)
                ppr.set("algn", "r")
                first_ppr = pn_sp.find(".//a:pPr", NS)
                if first_ppr is not None:
                    first_ppr.set("algn", "r")
            if runs:
                runs[0].find("a:t", NS).text = f"{page_no:02d}"
                for extra in runs[1:]:
                    extra.getparent().remove(extra)
        entries[part] = xml_bytes(sroot)

    used_rids = {el.get("Id") for el in pres_rels}
    rn = 1
    while f"rId{rn}" in used_rids:
        rn += 1
    new_pres_rid = f"rId{rn}"
    etree.SubElement(pres_rels, f"{{{REL_NS}}}Relationship", Id=new_pres_rid,
                     Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/slide",
                     Target=f"slides/{posixpath.basename(new_slide_part)}")
    new_sld_el = etree.Element(f"{{{P_NS}}}sldId")
    new_sld_el.set("id", str(max(int(el.get("id")) for el in sld_id_lst) + 1))
    new_sld_el.set(f"{{{R_NS}}}id", new_pres_rid)
    sld_id_lst.insert(len(sld_id_lst) - 1, new_sld_el)
    entries["ppt/presentation.xml"] = xml_bytes(pres)
    entries["ppt/_rels/presentation.xml.rels"] = xml_bytes(pres_rels)

    ct = etree.fromstring(entries["[Content_Types].xml"])
    exts = {(el.get("Extension") or "").lower() for el in ct.findall(f"{{{CT_NS}}}Default")}
    for ext, mime in (("mp4", "video/mp4"), ("png", "image/png")):
        if ext not in exts:
            etree.SubElement(ct, f"{{{CT_NS}}}Default", Extension=ext, ContentType=mime)
    etree.SubElement(ct, f"{{{CT_NS}}}Override", PartName=f"/{new_slide_part}",
                     ContentType="application/vnd.openxmlformats-officedocument.presentationml.slide+xml")
    entries["[Content_Types].xml"] = xml_bytes(ct)

    if "docProps/app.xml" in entries:
        app = etree.fromstring(entries["docProps/app.xml"])
        slides_el = app.find(f"{{{APP_NS}}}Slides")
        if slides_el is not None:
            slides_el.text = str(len(final_slides))
            entries["docProps/app.xml"] = xml_bytes(app)

    with zipfile.ZipFile(os.path.join(out_dir, pptx_name), "w", zipfile.ZIP_DEFLATED) as zf:
        for name, data in entries.items():
            zf.writestr(name, data)


if __name__ == "__main__":
    main()
