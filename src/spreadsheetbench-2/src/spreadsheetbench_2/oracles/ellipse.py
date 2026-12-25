"""Draw the six clockwise vertices from the public ellipse coordinates."""

import os
import openpyxl
import numpy as np
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import matplotlib.ticker as mticker


def is_num(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool) and np.isfinite(v)


def find_zero_crossing(branches, positive_x=True):
    for xs, ys in branches:
        for i in range(len(xs) - 1):
            x1, x2 = xs[i], xs[i + 1]
            y1, y2 = ys[i], ys[i + 1]
            if (x1 > 0 or x2 > 0) == positive_x and (y1 == 0 or y2 == 0 or (y1 < 0) != (y2 < 0)):
                x0 = 0.5 * (x1 + x2) if y1 == y2 else x1 - y1 * (x2 - x1) / (y2 - y1)
                if (x0 > 0) == positive_x:
                    return float(x0)
    xs = np.concatenate([b[0] for b in branches])
    ys = np.concatenate([b[1] for b in branches])
    mask = xs > 0 if positive_x else xs < 0
    return float(xs[mask][np.argmin(np.abs(ys[mask]))])


def draw_ellipse(ws):
    x_label = str(ws.cell(1, 1).value or "X")
    y_label = str(ws.cell(1, 2).value or "Y")

    raw_rows = []
    for r in range(2, ws.max_row + 1):
        xv = ws.cell(r, 1).value
        yv = ws.cell(r, 2).value
        if is_num(xv):
            raw_rows.append((float(xv), float(yv) if is_num(yv) else None))

    split_idx = None
    if len(raw_rows) >= 2:
        init_dir = np.sign(raw_rows[1][0] - raw_rows[0][0]) or 1.0
        for i in range(1, len(raw_rows)):
            if (raw_rows[i][0] - raw_rows[i - 1][0]) * init_dir <= 0:
                split_idx = i
                break

    if split_idx is not None:
        b1 = [(x, y) for x, y in raw_rows[:split_idx] if y is not None]
        b2 = [(x, y) for x, y in raw_rows[split_idx:] if y is not None]
    else:
        pts = [(x, y) for x, y in raw_rows if y is not None]
        mid_y = 0.5 * (max(y for _, y in pts) + min(y for _, y in pts))
        b1 = [(x, y) for x, y in pts if y >= mid_y]
        b2 = [(x, y) for x, y in pts if y < mid_y]

    b1.sort(key=lambda p: p[0])
    b2.sort(key=lambda p: p[0])
    x1, y1 = np.array([p[0] for p in b1]), np.array([p[1] for p in b1])
    x2, y2 = np.array([p[0] for p in b2]), np.array([p[1] for p in b2])

    if np.interp(0.0, x1, y1) >= np.interp(0.0, x2, y2):
        ux, uy, lx, ly = x1, y1, x2, y2
    else:
        ux, uy, lx, ly = x2, y2, x1, y1

    all_x = np.concatenate([ux, lx])
    all_y = np.concatenate([uy, ly])

    pt_A = (0.0, float(np.interp(0.0, ux, uy)))
    pt_D = (0.0, float(np.interp(0.0, lx, ly)))
    pt_C = (find_zero_crossing([(lx, ly), (ux, uy)], positive_x=True), 0.0)
    pt_F = (find_zero_crossing([(ux, uy), (lx, ly)], positive_x=False), 0.0)

    corner_ur = (pt_C[0], pt_A[1])
    m_ray = corner_ur[1] / corner_ur[0]
    diff_b = uy - m_ray * ux
    pt_B = None
    for i in range(len(ux) - 1):
        if ux[i + 1] > 0 and diff_b[i] >= 0.0 >= diff_b[i + 1]:
            denom = diff_b[i] - diff_b[i + 1]
            t = 0.0 if denom == 0 else diff_b[i] / denom
            pt_B = (float(ux[i] + t * (ux[i + 1] - ux[i])), float(uy[i] + t * (uy[i + 1] - uy[i])))
            break
    if pt_B is None:
        pos = ux > 0
        idx = int(np.argmin(np.abs(diff_b[pos])))
        pt_B = (float(ux[pos][idx]), float(uy[pos][idx]))

    y_D = pt_D[1]
    shelf = lx[(lx < -500_000) & (np.abs(ly - y_D) <= 10.0)]
    pt_E = None
    if len(shelf) >= 3:
        pt_E = (float(np.min(shelf)), y_D)
    else:
        for i in range(len(lx) - 1):
            if lx[i + 1] < -500_000:
                d1, d2 = ly[i] - y_D, ly[i + 1] - y_D
                if (d1 == 0 or d2 == 0 or (d1 > 0) != (d2 > 0)) and d1 != d2:
                    xc = float(lx[i] - d1 * (lx[i + 1] - lx[i]) / (d2 - d1))
                    if pt_F[0] + 100_000 < xc < -2_050_000:
                        pt_E = (xc, y_D)
                        break
    if pt_E is None:
        xe = -pt_B[0]
        pt_E = (float(xe), float(np.interp(xe, lx, ly)))

    fig, ax = plt.subplots(figsize=(12, 8), dpi=160)
    fig.patch.set_facecolor("white")
    ax.set_facecolor("white")

    ax.axhline(0, color="#666666", linewidth=1.1, zorder=2)
    ax.axvline(0, color="#666666", linewidth=1.1, zorder=2)

    ax.scatter(
        all_x, all_y, s=22, color="#1f77b4", edgecolors="#0f4c81",
        linewidths=0.4, zorder=3, label="Ellipse"
    )

    verts = [("A", pt_A), ("B", pt_B), ("C", pt_C), ("D", pt_D), ("E", pt_E), ("F", pt_F)]
    poly_pts = [p for _, p in verts] + [pt_A]
    ax.plot(
        [p[0] for p in poly_pts], [p[1] for p in poly_pts],
        linestyle="--", dashes=(6, 3.5), linewidth=2.1, color="#d62728",
        zorder=5, label="Clockwise A → B → C → D → E → F → A"
    )

    ax.plot(
        [0.0, corner_ur[0]], [0.0, corner_ur[1]],
        linestyle="-", linewidth=2.3, color="#1b9e3e",
        zorder=6, label="Origin to Bounding-Box Corner"
    )
    ax.scatter([0.0, corner_ur[0]], [0.0, corner_ur[1]], s=36, color="#1b9e3e", zorder=6)

    ax.scatter(
        [p[0] for _, p in verts], [p[1] for _, p in verts],
        s=64, color="#d62728", edgecolors="white", linewidths=1.1, zorder=7
    )
    for start, end in zip(poly_pts, poly_pts[1:]):
        top = tuple(a + 0.53 * (b-a) for a,b in zip(start,end))
        tail = tuple(a + 0.50 * (b-a) for a,b in zip(start,end))
        ax.annotate("", xy=top, xytext=tail, arrowprops=dict(arrowstyle="-|>", mutation_scale=14, lw=1.6, color="#b72026"), zorder=5)
    offsets = {"A": (-16, 28), "B": (-4, 15), "C": (15, -14), "D": (14, -15), "E": (-16, -15), "F": (-16, 13)}
    for name, (vx, vy) in verts:
        ax.annotate(
            (f"A  (0, {vy:,.0f})" if name == "A" else name), xy=(vx, vy), xytext=offsets[name], textcoords="offset points",
            ha="center", va="center", fontsize=12, fontweight="bold", color="#111111",
            bbox=dict(boxstyle="round,pad=0.22", facecolor="white", edgecolor="#d62728", lw=0.9, alpha=0.92),
            arrowprops=dict(arrowstyle="-", color="#333333", lw=0.85, shrinkA=1, shrinkB=4),
            zorder=8
        )

    x_lim = max(3_100_000.0, np.ceil(np.max(np.abs(all_x)) * 1.15 / 500_000.0) * 500_000.0)
    y_lim = max(19_000.0, np.ceil(np.max(np.abs(all_y)) * 1.22 / 2_500.0) * 2_500.0)
    ax.set_xlim(-x_lim, x_lim)
    ax.set_ylim(-y_lim, y_lim)

    ax.xaxis.set_major_locator(mticker.MultipleLocator(1_000_000))
    ax.xaxis.set_minor_locator(mticker.MultipleLocator(200_000))
    ax.yaxis.set_major_locator(mticker.MultipleLocator(5_000))
    ax.yaxis.set_minor_locator(mticker.MultipleLocator(1_000))
    fmt = mticker.FuncFormatter(lambda v, _: f"{int(round(v)):,}")
    ax.xaxis.set_major_formatter(fmt)
    ax.yaxis.set_major_formatter(fmt)

    ax.grid(True, which="major", color="#dcdcdc", linewidth=0.8, zorder=1)
    ax.grid(True, which="minor", color="#f0f0f0", linewidth=0.5, zorder=1)
    ax.tick_params(axis="both", which="major", labelsize=10)

    ax.set_xlabel(x_label, fontsize=12, fontweight="bold", labelpad=8)
    ax.set_ylabel(y_label, fontsize=12, fontweight="bold", labelpad=8)
    ax.set_title("Ellipse and its six clockwise vertices", fontsize=14, fontweight="bold", pad=12)
    ax.legend(loc="lower right", frameon=True, facecolor="white", edgecolor="#cccccc", fontsize=10)

    fig.tight_layout()
    return fig


def main():
    out_dir = "/workspace/output"
    os.makedirs(out_dir, exist_ok=True)
    wb = openpyxl.load_workbook("/workspace/input.xlsx", data_only=True)
    try:
        fig = draw_ellipse(wb.active)
    finally:
        wb.close()
    fig.savefig(os.path.join(out_dir, "answer.png"), dpi=160)
    plt.close(fig)


if __name__ == "__main__":
    main()
