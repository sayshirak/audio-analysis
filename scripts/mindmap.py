# -*- coding: utf-8 -*-
"""Render a left-to-right mindmap JPG from a JSON outline.

Usage:
    python mindmap.py <outline.json> <output.jpg>

Outline JSON:
    {"title": "中心主题",
     "branches": [{"name": "分支", "children": ["要点1", "要点2"]}, ...]}

The layout measures real text extents with the matplotlib renderer, so Chinese and
Latin labels can be mixed without the title / branch / leaf columns colliding.

Requires: pip install matplotlib
"""
import json
import sys

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib import font_manager

COLOR = "#6a6fd6"
TEXT_COLOR = "#333333"

DPI = 100
UNITS_PER_INCH = 20.0  # 1 layout unit = 0.05 inch

TITLE_SIZE = 15.0
BRANCH_SIZE = 12.0
LEAF_SIZE = 10.5

LEAF_STEP = 8.0        # vertical units per leaf
BRANCH_GAP = 3.0       # extra vertical units between branch blocks
MARGIN = 6.0
ROOT_GAP = 6.0         # title -> branch column
BRANCH_LEAF_GAP = 6.0  # branch column -> leaf column


def pick_font() -> None:
    for name in ("Microsoft YaHei", "SimHei", "Noto Sans CJK SC", "PingFang SC", "DejaVu Sans"):
        try:
            font_manager.findfont(name, fallback_to_default=False)
            plt.rcParams["font.sans-serif"] = [name]
            return
        except Exception:  # noqa: BLE001
            continue
    print("warning: no usable font found, text may be garbled", file=sys.stderr)


def main() -> None:
    if len(sys.argv) != 3:
        sys.exit("usage: python mindmap.py <outline.json> <output.jpg>")
    outline = json.loads(open(sys.argv[1], encoding="utf-8").read())
    out_path = sys.argv[2]
    pick_font()

    title = outline.get("title", "")
    branches = [b for b in outline.get("branches", []) if b.get("name")]
    if not branches:
        sys.exit("outline has no branches")

    # --- figure used only for text measurement; axes are replaced after layout ---
    probe_fig = plt.figure(figsize=(10, 10), dpi=DPI)
    probe_ax = probe_fig.add_axes([0, 0, 1, 1])
    probe_ax.axis("off")
    probe_fig.canvas.draw()
    renderer = probe_fig.canvas.get_renderer()

    def text_units(text: str, size: float, weight: str = "normal") -> float:
        t = probe_ax.text(0, 0, text, fontsize=size, weight=weight)
        bb = t.get_window_extent(renderer=renderer)
        t.remove()
        return (bb.width / DPI) * UNITS_PER_INCH

    title_w = text_units(title, TITLE_SIZE, "bold")
    branch_ws = [text_units(b["name"], BRANCH_SIZE, "bold") for b in branches]
    leaf_ws = [
        [text_units(c, LEAF_SIZE) for c in b.get("children", [])] for b in branches
    ]

    leaf_x = MARGIN + title_w + ROOT_GAP + max(branch_ws) + BRANCH_LEAF_GAP
    max_leaf_w = max((w for row in leaf_ws for w in row), default=0.0)
    width = leaf_x + max_leaf_w + MARGIN

    blocks = [max(len(b.get("children", [])), 1) for b in branches]
    height = sum(blocks) * LEAF_STEP + (len(branches) - 1) * BRANCH_GAP + 2 * MARGIN

    probe_fig.clear()
    plt.close(probe_fig)

    fig = plt.figure(figsize=(width / UNITS_PER_INCH, height / UNITS_PER_INCH), dpi=DPI)
    ax = fig.add_axes([0, 0, 1, 1])
    ax.set_xlim(0, width)
    ax.set_ylim(0, height)
    ax.axis("off")

    def line(x1, y1, x2, y2, lw=1.4):
        ax.plot([x1, x2], [y1, y2], color=COLOR, lw=lw, zorder=2,
                solid_capstyle="round")

    def curve(x1, y1, x2, y2):
        import numpy as np

        t = np.linspace(0, 1, 40)
        xm = (x1 + x2) / 2
        bx = (1 - t) ** 2 * x1 + 2 * (1 - t) * t * xm + t ** 2 * x2
        by = (1 - t) ** 2 * y1 + 2 * (1 - t) * t * ((y1 + y2) / 2) + t ** 2 * y2
        ax.plot(bx, by, color=COLOR, lw=1.4, zorder=1, solid_capstyle="round")

    def label(x, y, text, size, width_units, weight="normal"):
        ax.text(x, y, text, fontsize=size, weight=weight, color=TEXT_COLOR,
                ha="left", va="center", zorder=3)
        pad = 0.6
        line(x - pad, y - 1.6, x + width_units + pad, y - 1.6)

    root_y = height / 2
    ax.text(MARGIN, root_y, title, fontsize=TITLE_SIZE, weight="bold",
            color=TEXT_COLOR, ha="left", va="center", zorder=3)

    branch_x = MARGIN + title_w + ROOT_GAP
    root_right = MARGIN + title_w

    cursor = height - MARGIN
    for b, n, bw, lws in zip(branches, blocks, branch_ws, leaf_ws):
        children = b.get("children", [])
        block_top = cursor
        block_h = n * LEAF_STEP
        ys = [block_top - (i + 0.5) * LEAF_STEP for i in range(n)]
        by = sum(ys) / len(ys)

        curve(root_right, root_y, branch_x, by)
        line(branch_x - 0.6, by - 1.8, branch_x + bw + 0.6, by - 1.8)
        ax.text(branch_x, by, b["name"], fontsize=BRANCH_SIZE, weight="bold",
                color=TEXT_COLOR, ha="left", va="center", zorder=3)

        bx_end = branch_x + bw
        for child, cy, cw in zip(children, ys, lws):
            curve(bx_end, by, leaf_x, cy)
            label(leaf_x, cy, child, LEAF_SIZE, cw)

        cursor = block_top - block_h - BRANCH_GAP

    fig.savefig(out_path, format="jpg", facecolor="white", pad_inches=0.2)
    print(f"wrote {out_path}")


if __name__ == "__main__":
    main()
