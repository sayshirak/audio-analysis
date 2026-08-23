# -*- coding: utf-8 -*-
"""Render a left-to-right mindmap JPG from a JSON outline.

Usage:
    python mindmap.py <outline.json> <output.jpg>

Outline JSON:
    {"title": "中心主题",
     "branches": [{"name": "分支", "children": ["要点1", "要点2"]}, ...]}

Requires: pip install matplotlib
"""
import json
import sys

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib import font_manager

COLOR = "#6a6fd6"


def pick_font():
    for name in ("Microsoft YaHei", "SimHei", "Noto Sans CJK SC", "PingFang SC"):
        try:
            font_manager.findfont(name, fallback_to_default=False)
            plt.rcParams["font.sans-serif"] = [name]
            return
        except Exception:
            continue
    print("warning: no Chinese font found, text may be garbled", file=sys.stderr)


def main() -> None:
    if len(sys.argv) != 3:
        sys.exit("usage: python mindmap.py <outline.json> <output.jpg>")
    outline = json.loads(open(sys.argv[1], encoding="utf-8").read())
    out_path = sys.argv[2]
    pick_font()

    branches = outline["branches"]
    leaf_counts = [max(len(b.get("children", [])), 1) for b in branches]
    total_leaves = sum(leaf_counts)

    fig_h = max(6, total_leaves * 0.55)
    fig, ax = plt.subplots(figsize=(12.8, fig_h), dpi=100)
    ax.set_xlim(0, 100)
    ax.set_ylim(0, total_leaves)
    ax.axis("off")

    def label(x, y, text, size, weight="normal"):
        ax.text(x, y, text, fontsize=size, weight=weight, color="#333333",
                ha="left", va="center", zorder=3)
        # underline proportional to text length (CJK chars are roughly square)
        ax.plot([x - 0.5, x + len(text) * size * 0.145 + 0.5], [y - 0.32, y - 0.32],
                color=COLOR, lw=1.4, zorder=2)

    def curve(x1, y1, x2, y2):
        xm = (x1 + x2) / 2
        import numpy as np
        t = np.linspace(0, 1, 40)
        bx = (1 - t) ** 2 * x1 + 2 * (1 - t) * t * xm + t ** 2 * x2
        by = (1 - t) ** 2 * y1 + 2 * (1 - t) * t * ((y1 + y2) / 2) + t ** 2 * y2
        ax.plot(bx, by, color=COLOR, lw=1.4, zorder=1)

    root_y = total_leaves / 2
    ax.text(2, root_y, outline["title"], fontsize=14, weight="bold",
            color="#333333", ha="left", va="center", zorder=3)
    root_x = 2 + len(outline["title"]) * 2.1 + 1

    cursor = total_leaves
    branch_x, leaf_x = 28, 52
    for b, n in zip(branches, leaf_counts):
        children = b.get("children", [])
        ys = [cursor - i - 0.5 for i in range(n)]
        by = sum(ys) / len(ys)
        curve(root_x, root_y, branch_x - 1, by)
        label(branch_x, by, b["name"], 11, weight="bold")
        bx_end = branch_x + len(b["name"]) * 1.65 + 1
        for child, cy in zip(children, ys):
            curve(bx_end, by, leaf_x - 1, cy)
            label(leaf_x, cy, child, 10)
        cursor -= n

    fig.savefig(out_path, format="jpg", bbox_inches="tight",
                facecolor="white", pad_inches=0.4)
    print(f"wrote {out_path}")


if __name__ == "__main__":
    main()
