"""Check the layout of a four-part MusicXML score, not its musical accuracy.

Usage: python3 /app/validate_score.py [SCORE_PATH]
Exit status: 0 valid, 1 wrong layout, 2 unreadable file or malformed XML.
"""

import json
import sys
import xml.etree.ElementTree as ET

PARTS = (("P1", "Soprano"), ("P2", "Alto"), ("P3", "Tenor"), ("P4", "Bass"))


def children(node, name):
    return [child for child in node if child.tag.rpartition("}")[2] == name]


def text(node, name):
    found = children(node, name)
    return (found[0].text or "").strip() if found else None


def has_clef(measure, wanted):
    for attributes in children(measure, "attributes"):
        for clef in children(attributes, "clef"):
            try:
                octave = int(text(clef, "clef-octave-change") or 0)
            except ValueError:
                continue
            if (text(clef, "sign"), text(clef, "line")) == wanted and octave == 0:
                return True
    return False


def has_final_barline(measure):
    return any(
        bar.get("location", "right") == "right" and text(bar, "bar-style") == "light-heavy"
        for bar in children(measure, "barline")
    )


def layout_is_valid(root):
    if root.tag.rpartition("}")[2] != "score-partwise":
        return False
    lists = children(root, "part-list")
    if len(lists) != 1:
        return False
    listed = [(e.get("id"), text(e, "part-name")) for e in children(lists[0], "score-part")]
    parts = children(root, "part")
    if listed != list(PARTS) or [p.get("id") for p in parts] != [p for p, _ in PARTS]:
        return False
    for part in parts:
        measures = children(part, "measure")
        wanted = ("F", "4") if part.get("id") == "P4" else ("G", "2")
        if not measures or not has_clef(measures[0], wanted):
            return False
        if not has_final_barline(measures[-1]):
            return False
    return True


def fail(status, error):
    print(json.dumps({"error": error}, separators=(",", ":")), file=sys.stderr)
    return status


def main():
    path = sys.argv[1] if len(sys.argv) > 1 else "/app/score.musicxml"
    try:
        with open(path, "rb") as stream:
            data = stream.read()
    except OSError:
        return fail(2, "read")
    try:
        root = ET.fromstring(data)
    except (ET.ParseError, LookupError, ValueError):
        return fail(2, "xml")
    return 0 if layout_is_valid(root) else fail(1, "layout")


if __name__ == "__main__":
    sys.exit(main())
