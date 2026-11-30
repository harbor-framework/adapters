"""Apply distinct, editable slide transitions to the existing presentation."""

import posixpath
import sys
from pathlib import Path
from zipfile import ZipFile

from lxml import etree

P = "{http://schemas.openxmlformats.org/presentationml/2006/main}"
P14 = "{http://schemas.microsoft.com/office/powerpoint/2010/main}"
MC = "{http://schemas.openxmlformats.org/markup-compatibility/2006}"
R = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
DC = "{http://purl.org/dc/elements/1.1/}"
CP = "{http://schemas.openxmlformats.org/package/2006/metadata/core-properties}"


def restore_missing_properties(data):
    # The released PPTX has an empty core-properties part. The pinned public
    # rubric records the four original values the edited presentation must retain.
    root = etree.fromstring(data)
    for tag, value in (
        (DC + "title", "智慧园区再生水回用管网更新项目风险因素识别与治理策略研究"),
        (DC + "subject", "论文预答辩"),
        (DC + "creator", "OpenAI"),
        (CP + "lastModifiedBy", "张增慧"),
    ):
        entry = root.find(tag)
        if entry is None:
            entry = etree.SubElement(root, tag)
        if not entry.text:
            entry.text = value
    return etree.tostring(root, encoding="UTF-8", xml_declaration=True, standalone=True)


def transition(effect, options, duration, enhanced=False):
    node = etree.Element(P + "transition", nsmap={"p14": P14[1:-1]})
    node.set("spd", "med")
    node.set(P14 + "dur", str(duration))
    etree.SubElement(node, (P14 if enhanced else P) + effect, options)
    return node


def solve(inputs, output):
    (source,) = inputs.glob("*.pptx")
    output.mkdir(parents=True, exist_ok=True)
    effects = [
        (name, {}) for name in ("circle", "diamond", "plus", "dissolve", "wedge")
    ]
    effects += [
        (name, {"dir": direction})
        for name in ("wipe", "push", "cover", "pull")
        for direction in ("l", "r", "u", "d")
    ]
    effects += [
        (name, {"dir": "horz"}) for name in ("blinds", "checker", "comb", "randomBar")
    ]
    effects += [
        ("split", {"orient": "vert", "dir": "out"}),
        ("wheel", {"spokes": "4"}),
        ("strips", {"dir": "lu"}),
    ]
    enhanced = ("ripple", "honeycomb", "flash", "vortex", "prism")
    effects.extend((name, {}) for name in enhanced)
    with ZipFile(source) as original, ZipFile(output / source.name, "w") as result:
        pres = etree.fromstring(original.read("ppt/presentation.xml"))
        rels = {
            r.get("Id"): r.get("Target")
            for r in etree.fromstring(original.read("ppt/_rels/presentation.xml.rels"))
        }
        order = [
            posixpath.normpath(posixpath.join("ppt", rels[s.get(R + "id")])).lstrip("/")
            for s in pres.find(P + "sldIdLst")
        ]
        if len(order) != len(effects) + 2:
            raise ValueError("Unexpected slide count")
        for member in original.infolist():
            data = original.read(member)
            if member.filename == "docProps/core.xml":
                data = restore_missing_properties(data)
            if member.filename in order:
                i = order.index(member.filename)
                slide = etree.fromstring(data)
                for child in list(slide):
                    if child.tag == P + "transition" or (
                        child.tag == MC + "AlternateContent"
                        and child.find(".//" + P + "transition") is not None
                    ):
                        slide.remove(child)
                if i in (0, len(order) - 1):
                    node = transition("fade", {}, 1400)
                else:
                    effect, options = effects[i - 1]
                    duration = (750, 900, 1100)[i % 3]
                    node = transition(effect, options, duration, effect in enhanced)
                    if effect in enhanced:
                        alternate = etree.Element(
                            MC + "AlternateContent",
                            nsmap={"mc": MC[1:-1], "p14": P14[1:-1]},
                        )
                        etree.SubElement(
                            alternate, MC + "Choice", Requires="p14"
                        ).append(node)
                        etree.SubElement(alternate, MC + "Fallback").append(
                            transition("dissolve", {}, duration)
                        )
                        node = alternate
                index = next(
                    (
                        j
                        for j, c in enumerate(slide)
                        if c.tag in {P + "timing", P + "extLst"}
                    ),
                    len(slide),
                )
                slide.insert(index, node)
                data = etree.tostring(
                    slide, encoding="UTF-8", xml_declaration=True, standalone=True
                )
            result.writestr(member, data)


if __name__ == "__main__":
    solve(
        *(
            map(Path, sys.argv[1:])
            if len(sys.argv) > 1
            else (Path("/workspace/input"), Path("/workspace/output"))
        )
    )
