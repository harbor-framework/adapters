"""Render a range-linked OOXML sunburst when Calc cannot export its chart object."""

import math
import posixpath
from collections import defaultdict
from contextlib import closing
from xml.etree import ElementTree as ET
from zipfile import ZipFile

from openpyxl import load_workbook
from openpyxl.utils.cell import range_to_tuple

CX = "{http://schemas.microsoft.com/office/drawing/2014/chartex}"
A = "{http://schemas.openxmlformats.org/drawingml/2006/main}"


def related(archive, part, role):
    directory, name = posixpath.split(part)
    rels = ET.fromstring(archive.read(posixpath.join(directory, "_rels", name + ".rels")))
    for rel in rels:
        if rel.get("TargetMode") != "External" and rel.get("Type", "").endswith("/" + role):
            return posixpath.normpath(posixpath.join(directory, rel.attrib["Target"])).lstrip("/")
    raise ValueError(f"Missing {role} relationship in {part}")


def range_values(book, formula):
    """Use cached cell values from the range bound to the submitted chart."""
    if not formula:
        raise ValueError("Sunburst requires linked worksheet ranges")
    name = book.defined_names.get(formula)
    reference = name.attr_text if name else formula
    sheet, bounds = range_to_tuple(reference)
    left, top, right, bottom = bounds
    if not all(bounds) or (bottom - top + 1) * (right - left + 1) > 100_000:
        raise ValueError("Sunburst range exceeds renderer capacity")
    return list(
        book[sheet.replace("''", "'")].iter_rows(
            min_row=top, max_row=bottom, min_col=left, max_col=right, values_only=True
        )
    )


def read_sunburst(archive, workbook_part, part, book):
    root = ET.fromstring(archive.read(part))
    series = root.findall(f".//{CX}series")
    if len(series) != 1 or series[0].get("layoutId") != "sunburst":
        raise ValueError("Unsupported ChartEx layout")
    if any(
        root.find(f".//{CX}{name}") is not None
        for name in (
            "dataPt",
            "dataPoint",
            "spPr",
            "legend",
            "layoutPr",
            "txPr",
            "plotSurface",
            "dataLabel",
            "extLst",
        )
    ):
        raise ValueError("Sunburst has unsupported custom styling or layout")
    ident = series[0].find(CX + "dataId")
    sizes = cats = None
    if ident is not None:
        for data in root.findall(f"{CX}chartData/{CX}data"):
            if data.get("id") == ident.get("val"):
                for dim in data:
                    if dim.get("type") in ("cat", "size"):
                        values = range_values(book, dim.findtext(CX + "f"))
                        if dim.get("type") == "cat":
                            cats = values
                        else:
                            sizes = values
    if not cats or not sizes or len(cats) != len(sizes):
        raise ValueError("Sunburst category and size ranges do not align")
    totals = [defaultdict(float) for _ in cats[0]]
    for path, amounts in zip(cats, sizes):
        if any(c is None for c in path) or len(amounts) != 1:
            raise ValueError("Incomplete sunburst category or size")
        value = amounts[0]
        if (
            isinstance(value, bool)
            or not isinstance(value, (int, float))
            or not math.isfinite(value)
            or value < 0
        ):
            raise ValueError("Unusable cached sunburst size")
        for level, group in enumerate(totals, 1):
            group[tuple(str(s) for s in path[:level])] += value
    if sum(totals[0].values()) <= 0:
        raise ValueError("Sunburst has no positive area")
    title = root.find(f"{CX}chart/{CX}title")
    if title is not None and (
        title.get("pos", "t") != "t"
        or title.get("align", "ctr") != "ctr"
        or title.get("overlay", "0") not in {"0", "false"}
    ):
        raise ValueError("Unsupported sunburst title position")
    text = "".join(i.text or "" for i in title.iter(A + "t")) if title is not None else ""
    if title is not None and not text:
        raise ValueError("Unsupported linked or empty chart title")
    label_config = series[0].find(CX + "dataLabels")
    if label_config is not None and label_config.get("pos", "ctr") != "ctr":
        raise ValueError("Unsupported sunburst label position")
    labels = series[0].find(f"{CX}dataLabels/{CX}visibility")
    show_names = labels is not None and labels.get("categoryName") in {"1", "true"}
    if labels is not None and any(
        labels.get(flag, "0") not in {"0", "false"} for flag in ("seriesName", "value")
    ):
        raise ValueError("Unsupported sunburst label fields")
    theme = ET.fromstring(archive.read(related(archive, workbook_part, "theme")))
    scheme = theme.find(f".//{A}clrScheme")
    colors = ET.fromstring(archive.read(related(archive, part, "chartColorStyle")))
    palette = []
    if scheme is not None and colors.get("meth") == "cycle":
        for clr in colors:
            if clr.tag == A + "schemeClr" and not len(clr):
                themed = scheme.find(A + clr.get("val"))
                if themed is None or not len(themed):
                    raise ValueError("Unknown theme color")
                rgb = themed[0].get("lastClr") or themed[0].get("val")
                palette.append("#" + rgb)
            elif clr.tag == A + "srgbClr" and not len(clr):
                palette.append("#" + clr.attrib["val"])
            elif clr.tag.rsplit("}", 1)[-1] != "variation":
                raise ValueError("Unsupported chart color style")
    if not palette:
        raise ValueError("Missing chart color palette")
    return text, totals, palette, show_names


def render_sunburst(path, workbook_part, chart_part, target):
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.colors import to_rgb
    from matplotlib.patches import Wedge

    with (
        ZipFile(path) as archive,
        closing(load_workbook(path, read_only=True, data_only=True)) as book,
    ):
        title, totals, palette, show = read_sunburst(archive, workbook_part, chart_part, book)
    fig, ax = plt.subplots(figsize=(7, 7), dpi=150)
    try:
        depth = len(totals)
        ax.set(
            aspect="equal", xlim=(-depth - 0.12, depth + 0.12), ylim=(-depth - 0.12, depth + 0.12)
        )
        ax.axis("off")
        if title:
            ax.set_title(title, fontsize=15)
        parents = {(): (90.0, 450.0)}
        base = {key[0]: to_rgb(palette[i % len(palette)]) for i, key in enumerate(totals[0])}
        for level, group in enumerate(totals):
            next_parents = {}
            children = defaultdict(list)
            for key, value in group.items():
                if value:
                    children[key[:-1]].append((key, value))
            for parent, (start, stop) in parents.items():
                items = children[parent]
                total = sum(value for _, value in items)
                cursor = start
                for key, value in items:
                    end = cursor + (stop - start) * value / total
                    next_parents[key] = (cursor, end)
                    light = 0.45 * level / max(depth - 1, 1)
                    color = [c + (1 - c) * light for c in base[key[0]]]
                    ax.add_patch(
                        Wedge(
                            (0, 0),
                            level + 1,
                            90 - (end - 90),
                            90 - (cursor - 90),
                            width=1,
                            facecolor=color,
                            edgecolor="white",
                            linewidth=0.9,
                        )
                    )
                    if show:
                        angle = 180 - (cursor + end) / 2
                        radius = level + 0.58
                        direction = (angle + 90) % 180 - 90
                        x = radius * math.cos(math.radians(angle))
                        y = radius * math.sin(math.radians(angle))
                        ax.text(
                            x,
                            y,
                            key[-1],
                            ha="center",
                            va="center",
                            rotation=direction,
                            color="white" if sum(color) < 1.55 else "#171717",
                            fontsize=8,
                        )
                    cursor = end
            parents = next_parents
        fig.savefig(target, bbox_inches="tight", facecolor="white")
    finally:
        plt.close(fig)
