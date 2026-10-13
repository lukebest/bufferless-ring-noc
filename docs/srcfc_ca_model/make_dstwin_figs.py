#!/usr/bin/env python3
"""Slide-sized dstwin figures for the deck (fonts are sized for a 9.1 in wide slide area).

  figs/dstwin_w_sweep.png   seed-0 makespan vs window W, 4 operations in one row
  figs/dstwin_series.png    seed-0 completed throughput over time (hotspot read, uniform read) + per-seed makespans
Needs docs/srcfc_ca_model/dstwin_raw.json (make_dstwin_data.py) and the run directories under out/.
"""
import importlib.util
import json
import re
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
spec = importlib.util.spec_from_file_location("mr", REPO / "docs/cc_dstwin/make_report.py")
mr = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mr)

plt.rcParams.update({
    "font.sans-serif": ["Noto Sans CJK SC", "DejaVu Sans"], "axes.unicode_minus": False,
    "axes.spines.top": False, "axes.spines.right": False,
    "axes.titlesize": 9.5, "axes.titleweight": "bold", "axes.labelsize": 8.5,
    "xtick.labelsize": 8, "ytick.labelsize": 8, "legend.fontsize": 7.5, "figure.dpi": 100,
})
NAVY, TEAL, AMBER, RED, PURPLE, GRAY = "#1B2A41", "#0F7C82", "#E09F3E", "#C8553D", "#8E44AD", "#6B7280"
RAW = json.loads((HERE / "dstwin_raw.json").read_text())
LABEL = {"uniform_read": "均匀读", "uniform_write": "均匀写", "hotspot_read": "hotspot 读", "hotspot_write": "hotspot 写"}
FIGS = HERE / "figs"


def w_sweep():
    fig, axes = plt.subplots(1, 4, figsize=(9.1, 2.25))
    for ax, scene in zip(axes, mr.SCENES):
        sc = RAW["cc"]["scenes"][scene]
        sf = sc["srcfc"]["makespan"]
        for pat, color, mark, lab in ((r"off_dw(\d+)", NAVY, "o", "off+dstwin（整核）"),
                                      (r"off_dwp(\d+)", TEAL, "D", "off+dstwin（按端口）"),
                                      (r"srcfc_dw(\d+)", AMBER, "s", "srcfc+dstwin（整核）")):
            pts = sorted((int(m.group(1)), v["makespan"]) for k, v in sc.items() if (m := re.fullmatch(pat, k)))
            if pts:
                ax.plot([p[0] for p in pts], [(p[1] / sf - 1) * 100 for p in pts], marker=mark, ms=3.5, lw=1.2,
                        color=color, label=lab)
        ax.axhline(0, color="k", lw=0.9, label="srcfc")
        ax.axhline((sc["off"]["makespan"] / sf - 1) * 100, color=GRAY, ls="--", lw=1, label="off")
        ax.axhline((mr.BOUND_NS[scene] / sf - 1) * 100, color=RED, ls=":", lw=1.2, label="理论下限")
        ax.set_xscale("log", base=2)
        ax.set_xticks([2, 4, 8, 16, 32], ["2", "4", "8", "16", "32"])
        ax.set_title(LABEL[scene])
        ax.set_xlabel("每链路窗口 W")
        ax.set_ylim(max(-60, ax.get_ylim()[0]), min(60, ax.get_ylim()[1]))
        if scene == "uniform_read":
            ax.set_ylim(-35, 60)
        ax.grid(alpha=0.3)
    axes[0].set_ylabel("makespan 相对 srcfc（%，种子 0）")
    h, l = axes[0].get_legend_handles_labels()
    fig.legend(h, l, loc="lower center", ncol=6, frameon=False, fontsize=7.5)
    fig.tight_layout(rect=(0, 0.08, 1, 1))
    fig.savefig(FIGS / "dstwin_w_sweep.png", dpi=170)
    plt.close(fig)


def series_fig():
    pick = json.loads((REPO / "docs/cc_dstwin/pick.json").read_text())
    fig, axes = plt.subplots(1, 3, figsize=(9.1, 2.3), gridspec_kw={"width_ratios": [1, 1, 0.9]})
    for ax, scene in zip(axes[:2], ("hotspot_read", "uniform_read")):
        runs = {"off": mr.load(mr.BASELINE / f"{scene}_off"), "srcfc": mr.load(mr.BASELINE / f"{scene}_srcfc"),
                "dstwin": mr.load(REPO / pick[scene])}
        for key, color in (("off", GRAY), ("srcfc", NAVY), ("dstwin", TEAL)):
            s = runs[key]["series"]
            ax.plot([t for t, _ in s], [v for _, v in s], color=color, lw=1.1,
                    label=f"{key} {runs[key]['makespan']:.0f} ns")
        cap = 7680 if scene.startswith("uniform") else 1707
        ax.axhline(cap, color=RED, ls=":", lw=1.2, label=f"下限对应 {cap} B/ns")
        ax.set_title(f"{LABEL[scene]}（种子 0）：完成吞吐")
        ax.set_xlabel("时间 (ns)")
        ax.set_ylabel("B/ns")
        ax.grid(alpha=0.3)
        ax.set_ylim(0, cap * (1.62 if scene == "uniform_read" else 6.0))
        ax.legend(loc="upper center", ncol=2, frameon=False, columnspacing=1.0, handlelength=1.4)
    ax = axes[2]
    ur = RAW["four_ops"]["uniform_read"]["schemes"]
    seeds = sorted(set(map(int, ur["srcfc"]["seeds"])) & set(map(int, ur["dstwin"]["seeds"])))
    for s in seeds:
        a, b = ur["srcfc"]["seeds"][str(s)], ur["dstwin"]["seeds"][str(s)]
        ax.plot([0, 1], [a, b], color=TEAL if b < a else RED, lw=1.1, marker="o", ms=3.5, alpha=0.85)
    ax.axhline(RAW["four_ops"]["uniform_read"]["bound_ns"], color=RED, ls=":", lw=1.2)
    ax.set_ylim(2800, 6300)
    ax.set_xticks([0, 1], ["srcfc", "dstwin"])
    ax.set_xlim(-0.3, 1.3)
    ax.set_ylabel("makespan (ns)")
    nb = sum(1 for s in seeds if ur["dstwin"]["seeds"][str(s)] > ur["srcfc"]["seeds"][str(s)])
    ax.set_title(f"均匀读 {len(seeds)} 个种子配对")
    ax.text(0.5, 0.97, f"青：dstwin 更短 {len(seeds) - nb} 个\n红：更长 {nb} 个", transform=ax.transAxes,
            ha="center", va="top", fontsize=7.5)
    ax.grid(alpha=0.3, axis="y")
    fig.tight_layout()
    fig.savefig(FIGS / "dstwin_series.png", dpi=170)
    plt.close(fig)


if __name__ == "__main__":
    w_sweep()
    series_fig()
    print("wrote figs/dstwin_w_sweep.png, figs/dstwin_series.png")
