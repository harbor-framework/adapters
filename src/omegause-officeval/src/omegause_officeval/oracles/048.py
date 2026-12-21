"""Animate eight case studies after one click and embed a synthesized sound in the last entrance."""

import io
import math
import os
import posixpath
import random
import re
import struct
import sys
import wave
import zipfile
from lxml import etree as ET

# Template ambiguities resolved deterministically:
# 1. Timeline scaffold (axis, year badges, and leader lines) stays visible on Slide 1 while
#    each case's 4 card shapes animate together as one group after a single initial click.
# 2. Urgency is expressed with fast directional Fly In (presetID=2, 250 ms duration, 300 ms
#    interval between consecutive cases, 2.35 s total span) from top/bottom toward the axis.
# 3. Since no audio file is supplied in /workspace/input, a deterministic multi-layer explosion
#    WAV is synthesized (unless an input .wav exists) and attached to the 8th case's entrance.

P_NS = "http://schemas.openxmlformats.org/presentationml/2006/main"
A_NS = "http://schemas.openxmlformats.org/drawingml/2006/main"
R_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
CT_NS = "http://schemas.openxmlformats.org/package/2006/content-types"
REL_NS = "http://schemas.openxmlformats.org/package/2006/relationships"
NS = {"p": P_NS, "a": A_NS, "r": R_NS}
YEAR_RE = re.compile(r"^\s*\d{4}\s*(—\s*\d{4})?\s*(以来)?\s*$")

for _pfx, _uri in NS.items():
    ET.register_namespace(_pfx, _uri)


def make_explosion_wav() -> bytes:
    sr, dur = 22050, 1.2
    n = int(sr * dur)
    rng = random.Random(0)
    lp, samples = 0.0, []
    for i in range(n):
        t = i / sr
        noise = rng.uniform(-1.0, 1.0)
        lp += max(0.04, 0.65 * math.exp(-t * 3.5)) * (noise - lp)
        boom = math.sin(2.0 * math.pi * (38.0 + 90.0 * math.exp(-t * 14.0)) * t) * math.exp(-t * 5.5)
        crack = noise * math.exp(-t * 35.0)
        rumble = lp * 1.6 * math.exp(-t * 2.4)
        val = math.tanh((0.85 * crack + 0.95 * boom + 0.9 * rumble) * 1.8) * 0.92 * min(1.0, (dur - t) / 0.12)
        samples.append(int(max(-32767, min(32767, round(val * 32767)))))
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(struct.pack(f"<{n}h", *samples))
    return buf.getvalue()


def find_slide1_cases(sld_root, page_cx: int, page_cy: int):
    sp_tree = sld_root.find("./p:cSld/p:spTree", NS)
    valid_tags = {f"{{{P_NS}}}sp", f"{{{P_NS}}}pic", f"{{{P_NS}}}graphicFrame", f"{{{P_NS}}}cxnSp"}
    shapes = []
    for el in sp_tree.iter():
        if el.tag not in valid_tags:
            continue
        nv = el.find(".//p:cNvPr", NS)
        if nv is None or nv.get("id") is None:
            continue
        off = el.find("./p:spPr/a:xfrm/a:off", NS)
        ext = el.find("./p:spPr/a:xfrm/a:ext", NS)
        x = int(off.get("x", "0")) if off is not None else 0
        y = int(off.get("y", "0")) if off is not None else 0
        cx = int(ext.get("cx", "0")) if ext is not None else 0
        cy = int(ext.get("cy", "0")) if ext is not None else 0
        txt = "".join(t.text or "" for t in el.iter(f"{{{A_NS}}}t"))
        shapes.append({"sid": int(nv.get("id")), "cx": cx, "cy": cy, "xc": x + cx / 2.0, "yc": y + cy / 2.0, "text": txt})
    badges = sorted((s for s in shapes if YEAR_RE.match(s["text"])), key=lambda s: s["xc"])
    xs = [b["xc"] for b in badges]
    half = max(min((xs[i + 1] - xs[i] for i in range(len(xs) - 1)), default=page_cx / 8.0) * 0.55, page_cx / 24.0)
    return [[
        s for s in shapes
        if s is not b and s["cx"] != 0 and s["cy"] != 0 and abs(s["xc"] - b["xc"]) <= half
        and abs(s["cx"]) <= page_cx * 0.5 and abs(s["cy"]) <= page_cy * 0.5 and abs(s["yc"] - b["yc"]) <= page_cy * 0.22
    ] for b in badges]


def pel(parent, tag: str, **attrs):
    return ET.SubElement(parent, f"{{{P_NS}}}{tag}", **attrs)


def build_timing(cases, page_cy: int, audio_rid: str, audio_name: str):
    nid = 0
    def next_id() -> str:
        nonlocal nid
        nid += 1
        return str(nid)

    timing = ET.Element(f"{{{P_NS}}}timing")
    root_ctn = pel(pel(pel(timing, "tnLst"), "par"), "cTn", id=next_id(), dur="indefinite", restart="never", nodeType="tmRoot")
    seq = pel(pel(root_ctn, "childTnLst"), "seq", concurrent="1", nextAc="seek")
    seq_ctn = pel(seq, "cTn", id=next_id(), dur="indefinite", nodeType="mainSeq")
    click_ctn = pel(pel(pel(seq_ctn, "childTnLst"), "par"), "cTn", id=next_id(), fill="hold")
    pel(pel(click_ctn, "stCondLst"), "cond", delay="indefinite")
    grp_ctn = pel(pel(pel(click_ctn, "childTnLst"), "par"), "cTn", id=next_id(), fill="hold")
    pel(pel(grp_ctn, "stCondLst"), "cond", delay="0")
    eff_list = pel(grp_ctn, "childTnLst")
    for ev, tag in (("onPrev", "prevCondLst"), ("onNext", "nextCondLst")):
        pel(pel(pel(pel(seq, tag), "cond", evt=ev, delay="0"), "tgtEl"), "sldTgt")

    bld_lst = pel(timing, "bldLst")
    for k, parts in enumerate(cases):
        from_top = parts[0]["yc"] < page_cy / 2.0
        subtype, y_start = ("1", "0-#ppt_h/2") if from_top else ("4", "1+#ppt_h/2")
        for j, part in enumerate(parts):
            sid = str(part["sid"])
            ectn = pel(pel(eff_list, "par"), "cTn", id=next_id(), presetID="2", presetClass="entr", presetSubtype=subtype,
                       fill="hold", grpId=str(k), nodeType="clickEffect" if (k == 0 and j == 0) else "withEffect")
            pel(pel(ectn, "stCondLst"), "cond", delay=str(k * 300))
            ech = pel(ectn, "childTnLst")

            s_el = pel(ech, "set")
            s_bhv = pel(s_el, "cBhvr")
            pel(pel(pel(s_bhv, "cTn", id=next_id(), dur="1", fill="hold"), "stCondLst"), "cond", delay="0")
            pel(pel(s_bhv, "tgtEl"), "spTgt", spid=sid)
            pel(pel(s_bhv, "attrNameLst"), "attrName").text = "style.visibility"
            pel(pel(s_el, "to"), "strVal", val="visible")

            for attr, v0, v1 in (("ppt_x", "#ppt_x", "#ppt_x"), ("ppt_y", y_start, "#ppt_y")):
                anim = pel(ech, "anim", calcmode="lin", valueType="num")
                abhv = pel(anim, "cBhvr", additive="base")
                pel(abhv, "cTn", id=next_id(), dur="250", fill="hold")
                pel(pel(abhv, "tgtEl"), "spTgt", spid=sid)
                pel(pel(abhv, "attrNameLst"), "attrName").text = attr
                tavs = pel(anim, "tavLst")
                for tm_v, expr in (("0", v0), ("100000", v1)):
                    pel(pel(pel(tavs, "tav", tm=tm_v), "val"), "strVal", val=expr)

            if k == len(cases) - 1 and j == 0:
                mnode = pel(pel(pel(ectn, "subTnLst"), "audio"), "cMediaNode", vol="80000")
                mctn = pel(mnode, "cTn", id=next_id(), fill="hold", display="0")
                pel(pel(mctn, "stCondLst"), "cond", delay="0")
                pel(pel(pel(pel(mctn, "endCondLst"), "cond", evt="onStopAudio", delay="0"), "tgtEl"), "sldTgt")
                pel(pel(mnode, "tgtEl"), "sndTgt", name=audio_name).set(f"{{{R_NS}}}embed", audio_rid)

            pel(bld_lst, "bldP", spid=sid, grpId=str(k), animBg="1")
    return timing


def solve(in_dir: str, out_dir: str) -> None:
    pptx_name = "演示文稿1.pptx"
    if not os.path.isfile(os.path.join(in_dir, pptx_name)):
        pptx_name = sorted(f for f in os.listdir(in_dir) if f.lower().endswith(".pptx") and not f.startswith("~$"))[0]
    wav_cands = sorted(f for f in os.listdir(in_dir) if f.lower().endswith(".wav"))
    wav_bytes = open(os.path.join(in_dir, wav_cands[0]), "rb").read() if wav_cands else make_explosion_wav()

    with zipfile.ZipFile(os.path.join(in_dir, pptx_name), "r") as zf:
        entries = {info.filename: zf.read(info.filename) for info in zf.infolist() if not info.is_dir()}

    pres = ET.fromstring(entries["ppt/presentation.xml"])
    sz = pres.find("./p:sldSz", NS)
    page_cx = int(sz.get("cx", "12191695")) if sz is not None else 12191695
    page_cy = int(sz.get("cy", "6858000")) if sz is not None else 6858000
    rmap = {r.get("Id"): r.get("Target") for r in ET.fromstring(entries["ppt/_rels/presentation.xml.rels"])}
    tgt = rmap[pres.find("./p:sldIdLst/p:sldId", NS).get(f"{{{R_NS}}}id")].replace("\\", "/")
    slide1_part = tgt.lstrip("/") if tgt.startswith("/") else posixpath.normpath(posixpath.join("ppt", tgt))

    audio_name, idx = "explosion.wav", 1
    while f"ppt/media/{audio_name}" in entries:
        audio_name = f"explosion_{idx}.wav"
        idx += 1
    media_part = f"ppt/media/{audio_name}"
    entries[media_part] = wav_bytes

    ct_root = ET.fromstring(entries["[Content_Types].xml"])
    if not any((el.get("Extension") or "").lower() == "wav" for el in ct_root.findall(f"{{{CT_NS}}}Default")):
        ct_root.insert(0, ET.Element(f"{{{CT_NS}}}Default", Extension="wav", ContentType="audio/wav"))
    entries["[Content_Types].xml"] = ET.tostring(ct_root, xml_declaration=True, encoding="UTF-8", standalone=True)

    sdir, sfile = posixpath.split(slide1_part)
    srels_part = f"{sdir}/_rels/{sfile}.rels" if sdir else f"_rels/{sfile}.rels"
    srels_root = ET.fromstring(entries[srels_part]) if srels_part in entries else ET.Element(f"{{{REL_NS}}}Relationships")
    used = [int(m.group(1)) for r in srels_root for m in [re.match(r"^rId(\d+)$", r.get("Id") or "")] if m]
    audio_rid = f"rId{(max(used) + 1) if used else 1}"
    ET.SubElement(srels_root, f"{{{REL_NS}}}Relationship", Id=audio_rid,
                  Type=f"{R_NS}/audio", Target=posixpath.relpath(media_part, sdir or "."))
    entries[srels_part] = ET.tostring(srels_root, xml_declaration=True, encoding="UTF-8", standalone=True)

    sld_root = ET.fromstring(entries[slide1_part])
    for old_tm in sld_root.findall("./p:timing", NS):
        sld_root.remove(old_tm)
    timing_el = build_timing(find_slide1_cases(sld_root, page_cx, page_cy), page_cy, audio_rid, audio_name)
    ext_lst = sld_root.find("./p:extLst", NS)
    sld_root.insert(list(sld_root).index(ext_lst), timing_el) if ext_lst is not None else sld_root.append(timing_el)
    entries[slide1_part] = ET.tostring(sld_root, xml_declaration=True, encoding="UTF-8", standalone=True)

    os.makedirs(out_dir, exist_ok=True)
    out_path = os.path.join(out_dir, pptx_name)
    tmp_path = out_path + ".tmp"
    with zipfile.ZipFile(tmp_path, "w", compression=zipfile.ZIP_DEFLATED) as zout:
        for name, data in entries.items():
            zout.writestr(name, data)
    os.replace(tmp_path, out_path)


if __name__ == "__main__":
    solve(
        sys.argv[1] if len(sys.argv) > 1 else "/workspace/input",
        sys.argv[2] if len(sys.argv) > 2 else "/workspace/output",
    )
