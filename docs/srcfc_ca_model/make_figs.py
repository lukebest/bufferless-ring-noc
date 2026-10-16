#!/usr/bin/env python3
"""Figures for the source flow-control CA model deck. Reads simulator outputs under out/."""
import json
import sys
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import FancyBboxPatch, Rectangle

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
FIGS = HERE / "figs"
FIGS.mkdir(parents=True, exist_ok=True)
sys.path.insert(0, str(REPO / "tests/soc_sim"))

plt.rcParams.update({
    "font.sans-serif": ["Noto Sans CJK SC", "DejaVu Sans"],
    "axes.unicode_minus": False,
    "axes.spines.top": False,
    "axes.spines.right": False,
    "axes.titleweight": "bold",
    "axes.titlesize": 13,
    "axes.labelsize": 11,
    "xtick.labelsize": 10,
    "ytick.labelsize": 10,
    "legend.fontsize": 9,
    "figure.dpi": 100,
})

NAVY = "#1B2A41"
TEAL = "#0F7C82"
AMBER = "#E09F3E"
RED = "#C8553D"
PURPLE = "#8E44AD"
GRAY = "#6B7280"
LIGHT = "#CBD5E1"
COLOR = {
    "off": GRAY, "srcfc": AMBER, "itag_age": TEAL, "itag_deficit": PURPLE,
    "etag_fc": RED, "dbid": "#3B82F6",
}
NAME = {
    "off": "off", "srcfc": "srcfc", "itag_age": "itag_age", "itag_deficit": "itag_deficit",
    "etag_fc": "etag_fc", "dbid": "dbid", "deficit": "deficit", "aimd_t20": "aimd",
    "hat_t50": "hat", "ecn_t25": "ecn", "tagwin": "tagwin",
}

# Capacity numbers derived in the deck.
MUX_LINKS = 96
MUX_BPN = 32 * 2.5            # B/ns per link per direction
MUX_CAP = MUX_LINKS * MUX_BPN  # 7680
HOT_LINK_SHARE = 18 / 32       # partition 0 (17/32) + partition 8 (1/32) share one link per top
HOT_CAP = 12 * MUX_BPN / HOT_LINK_SHARE
TOTAL_BYTES = 120 * 96 * 4 * 512

DATA = json.loads((HERE / "data.json").read_text())


def save(fig, name):
    fig.savefig(FIGS / name, dpi=200, bbox_inches="tight", facecolor="white")
    plt.close(fig)


def load_curves():
    """curves[(pattern, op)] = [(offered, goodput, avg_latency), ...] over P = 2^-9..1, from load_curve_v3.json."""
    lc = json.loads((HERE / "load_curve_v3.json").read_text())
    if not lc.get("complete"):
        raise SystemExit("load_curve_v3.json is incomplete: " + str(lc.get("missing")))
    return {(pat, op): [tuple(p) for p in lc["curves"][pat][op]] for pat in ("uniform", "hotspot") for op in ("read", "write")}


def peak_point(pts):
    """(index, offered, goodput, latency) of the highest-goodput point of an open-loop curve."""
    i = max(range(len(pts)), key=lambda k: pts[k][1])
    return (i,) + tuple(pts[i])


def closed_loop_rate(op_key):
    """Closed-loop off baseline (data_v3.json seed 0) as throughput = total bytes / makespan (B/ns)."""
    d3 = json.loads((HERE / "data_v3.json").read_text())
    return TOTAL_BYTES / d3["makespan"][op_key]["off"]


def fig_curves():
    curves = load_curves()
    style = {"uniform": dict(color=NAVY, marker="o", ls="-"),
             "hotspot": dict(color=RED, marker="s", ls="--")}
    label = {"uniform": "均匀", "hotspot": "hotspot"}
    cap = {"uniform": MUX_CAP, "hotspot": HOT_CAP}
    xcl = {"uniform": 1.7e5, "hotspot": 3.0e5}      # closed-loop markers sit right of the open-loop axis end
    for kind, idx, ylab, figsize in (
            ("goodput", 1, "goodput (B/ns)", (7.6, 3.3)),
            ("latency", 2, "平均时延 (ns)", (7.6, 2.2))):
        fig, axes = plt.subplots(1, 2, figsize=figsize, sharey=True)
        for ax, op in zip(axes, ("read", "write")):
            for pat in ("uniform", "hotspot"):
                pts = curves[(pat, op)]
                ax.plot([p[0] for p in pts], [p[idx] for p in pts], lw=1.8, ms=4.2,
                        label=label[pat], **style[pat])
                i, off, g, lat = peak_point(pts)
                ax.plot([off], [pts[i][idx]], marker="*", ms=13, color=style[pat]["color"], mec="black",
                        mew=0.6, ls="none", zorder=5)
                if kind == "goodput":
                    # P = 1 end point and the sampled peak, labelled as % of the capacity bound
                    ax.annotate(f"P=1: {pts[-1][1]:,.0f} ({pts[-1][1] / cap[pat]:.0%})",
                                xy=(pts[-1][0], pts[-1][1]),
                                xytext=(8, (-20 if op == "write" else 9) if pat == "hotspot" else (-17 if op == "read" else 9)),
                                textcoords="offset points", ha="right", fontsize=7.8,
                                color=style[pat]["color"])
                    ax.annotate(f"峰值 {g:,.0f} ({g / cap[pat]:.0%})",
                                xy=(off, g), xytext=(-8, 16) if pat == "hotspot" else ((0, -20) if op == "write" else (-8, 10)),
                                textcoords="offset points", ha="center" if (pat == "uniform" and op == "write") else "right", fontsize=7.8,
                                color=style[pat]["color"])
                    cl = closed_loop_rate(f"{pat}_{op}")
                    ax.plot([xcl[pat]], [cl], marker="D", ms=6, mfc="white", mec=style[pat]["color"], mew=1.6,
                            ls="none", zorder=5)
                    ax.annotate(f"{cl:,.0f}", xy=(xcl[pat], cl), xytext=(0, 7), textcoords="offset points",
                                ha="center", fontsize=7.5, color=style[pat]["color"])
            if kind == "goodput":
                for pat in ("uniform", "hotspot"):
                    ax.hlines(cap[pat], 150, 1.05e5, color=style[pat]["color"], lw=1, ls=":", alpha=0.85)
                ax.text(160, MUX_CAP * 1.02, f"均匀上限 {MUX_CAP:,.0f}", color=NAVY, fontsize=7.8, va="bottom")
                ax.text(1.0e5, HOT_CAP * 1.04, f"hotspot 上限 {HOT_CAP:,.0f}", color=RED, fontsize=7.8, va="bottom", ha="right")
                ax.plot([150, 1e4], [150, 1e4], color=LIGHT, lw=1, zorder=0, label="goodput = 注入率")
                ax.set_ylim(0, 8700)
                ax.axvline(1.25e5, color=GRAY, lw=0.8, ls="-", alpha=0.5)
                ax.text(2.2e5, 8300, "闭环 off", ha="center", fontsize=7.8, color=GRAY)
                ax.set_xlim(150, 4.5e5)
            else:
                ax.set_ylim(0, 8000)
                ax.set_xlim(150, 1.4e5)
            ax.set_xscale("log")
            ax.set_xlabel("注入率 offered (B/ns，对数；P=1 为 92,160)" if kind == "latency" else "")
            ax.set_title(("读" if op == "read" else "写") + (" goodput" if kind == "goodput" else " 平均时延"),
                         fontsize=11)
            ax.grid(alpha=0.25)
            ax.tick_params(labelsize=8.5)
            if kind == "goodput":
                ax.set_xticklabels([])
        axes[0].set_ylabel(ylab, fontsize=9.5)
        if kind == "goodput":
            h, l = axes[0].get_legend_handles_labels()
            from matplotlib.lines import Line2D
            h += [Line2D([], [], marker="*", ms=11, color="w", mfc=GRAY, mec="black", mew=0.6),
                  Line2D([], [], marker="D", ms=6, color="w", mfc="white", mec=GRAY, mew=1.6)]
            l += ["开环采样峰值", "闭环 off：总字节 ÷ makespan"]
            fig.legend(h, l, loc="lower center", ncol=5, frameon=False, fontsize=8,
                       bbox_to_anchor=(0.5, -0.02))
            fig.tight_layout(rect=(0, 0.07, 1, 1))
        else:
            fig.tight_layout()
        save(fig, f"curve_{kind}.png")
    return curves


def fig_mech():
    """Time series of the uniform-read collapse (from mech_v3.json, built by make_mech_v3.py)."""
    m = json.loads((HERE / "mech_v3.json").read_text())["runs"]
    sel = [("ur_p16", "P=1/16（注入 5,767）", TEAL), ("ur_p8", "P=1/8（注入 11,528）", AMBER),
           ("ur_p1", "P=1（注入 92,160）", RED)]
    fig, (a1, a2) = plt.subplots(2, 1, figsize=(5.8, 3.0), sharex=True)
    for key, lab, c in sel:
        ts = m[key]["series"]
        t = [x["t_ns"] / 1000 for x in ts]
        a1.plot(t, [x["goodput"] for x in ts], color=c, lw=1.5, label=lab)
        a2.plot(t, [x["live_mean"] for x in ts], color=c, lw=1.5)
    a1.axhline(MUX_CAP, color=NAVY, lw=1, ls=":")
    a1.text(39.8, MUX_CAP * 1.015, f"上限 {MUX_CAP:,.0f}", color=NAVY, fontsize=8, ha="right", va="bottom")
    a1.set_ylim(0, 9000)
    a1.set_ylabel("goodput (B/ns)\n每 1 µs 窗口", fontsize=9)
    h, l = a1.get_legend_handles_labels()
    fig.legend(h, l, loc="upper center", ncol=3, frameon=False, fontsize=7.4, bbox_to_anchor=(0.5, 1.02),
               handlelength=1.4, columnspacing=1.0)
    a2.axhline(120 * 512, color=NAVY, lw=1, ls=":")
    a2.text(39.8, 120 * 512 * 1.02, "120 × 512 = 61,440（outstanding 上限）", color=NAVY, fontsize=8,
            ha="right", va="bottom")
    a2.set_ylim(0, 72000)
    a2.set_ylabel("在途事务数\n（已发出未完成）", fontsize=9)
    a2.set_xlabel("时间 (µs)", fontsize=9)
    for ax in (a1, a2):
        ax.grid(alpha=0.25)
        ax.tick_params(labelsize=8.5)
    fig.tight_layout(rect=(0, 0, 1, 0.94))
    save(fig, "mech_time.png")


def fig_funnel():
    items = [
        ("AIC 最大注入（P=1）", 92160, GRAY),
        ("HA 读数据产生能力\n192×134", 192 * 134, AMBER),
        ("3DIO Mux 出口\n96×32 B×2.5 GHz", MUX_CAP, NAVY),
        ("均匀：实测线性区上端", 5767, TEAL),
        ("hotspot：热链路折算上限", HOT_CAP, RED),
        ("hotspot：实测线性区上端", 1445, "#E7A092"),
    ]
    fig, ax = plt.subplots(figsize=(7.4, 5.2))
    ys = range(len(items))[::-1]
    for y, (name, v, c) in zip(ys, items):
        ax.barh(y, v, color=c, height=0.62)
        ax.text(v * 1.08, y, f"{v:,.0f} B/ns", va="center", fontsize=10)
    ax.set_yticks(list(ys))
    ax.set_yticklabels([i[0] for i in items])
    ax.set_xscale("log")
    ax.set_xlim(500, 4e5)
    ax.set_xlabel("带宽 (B/ns，对数)")
    ax.grid(axis="x", alpha=0.25)
    fig.tight_layout()
    save(fig, "funnel.png")


def fig_bdp():
    curves = load_curves()
    cases = []
    for name, key in (("均匀读", ("uniform", "read")), ("hotspot 读", ("hotspot", "read"))):
        _, _, g, lat = peak_point(curves[key])
        cases.append((name, g * lat / 512 / 120))      # in-flight txns per core at the sampled peak (Little)
    fig, ax = plt.subplots(figsize=(5.6, 4.6))
    x = range(len(cases))
    ax.bar([i - 0.2 for i in x], [c[1] for c in cases], width=0.38, color=TEAL, label="峰值点所需在途事务 / core")
    ax.bar([i + 0.2 for i in x], [512, 512], width=0.38, color=GRAY, label="硬件允许（读 outstanding 512）")
    for i, (name, v) in enumerate(cases):
        ax.text(i - 0.2, v * 1.15, f"{v:.1f}", ha="center", fontsize=11, color=TEAL, fontweight="bold")
        ax.text(i + 0.2, 512 * 1.15, "512", ha="center", fontsize=11, color=GRAY)
        ax.annotate("", xy=(i - 0.2, v * 1.9), xytext=(i - 0.2, 480),
                    arrowprops=dict(arrowstyle="<->", color=RED, lw=1.2))
        ax.text(i - 0.17, (v * 480) ** 0.5, f" {512 / v:.0f}×", ha="left", va="center", fontsize=12,
                color=RED, fontweight="bold")
    ax.set_yscale("log")
    ax.set_ylim(1, 3000)
    ax.set_xticks(list(x))
    ax.set_xticklabels([c[0] for c in cases])
    ax.set_ylabel("每 core 在途事务数（对数）")
    ax.legend(frameon=False, loc="upper center", bbox_to_anchor=(0.5, -0.1), ncol=2, fontsize=9)
    ax.grid(axis="y", alpha=0.25)
    fig.tight_layout()
    save(fig, "bdp.png")


def fig_operating():
    m = DATA["makespan"]
    rows = [
        ("均匀读", TOTAL_BYTES / m["uniform_read"]["off"], MUX_CAP),
        ("均匀写", TOTAL_BYTES / m["uniform_write"]["off"], MUX_CAP),
        ("hotspot 读", TOTAL_BYTES / m["hotspot_read"]["off"], HOT_CAP),
        ("hotspot 写", TOTAL_BYTES / m["hotspot_write"]["off"], HOT_CAP),
    ]
    fig, ax = plt.subplots(figsize=(7.2, 3.8))
    for i, (name, g, cap) in enumerate(rows):
        ax.barh(i, 1.0, color="#EEF2F6", height=0.6)
        frac = g / cap
        c = NAVY if name.startswith("均匀") else RED
        ax.barh(i, frac, color=c, height=0.6)
        ax.text(frac + 0.015, i, f"{g:,.0f} / {cap:,.0f} B/ns = {frac:.0%}", va="center", fontsize=10)
    ax.set_yticks(range(len(rows)))
    ax.set_yticklabels([r[0] for r in rows])
    ax.invert_yaxis()
    ax.set_xlim(0, 1.35)
    ax.set_xticks([0, 0.25, 0.5, 0.75, 1.0])
    ax.set_xticklabels(["0", "25%", "50%", "75%", "100%"])
    ax.set_xlabel("off 方案闭环 makespan 折算吞吐 / 容量上限")
    ax.grid(axis="x", alpha=0.25)
    fig.tight_layout()
    save(fig, "operating.png")


def front_line(ax, pts):
    pts = sorted(set(pts))
    if len(pts) >= 2:
        ax.plot([p[0] for p in pts], [p[1] for p in pts], "--", color=RED, lw=1.2, zorder=1)


def fig_pareto_grid():
    scenes = DATA["scenes"]
    titles = {
        "uniform_read": "均匀读", "uniform_write": "均匀写", "hotspot_read": "hotspot 读",
        "hotspot_write": "hotspot 写", "broadcast": "broadcast", "gather": "gather",
        "reduce": "reduce", "allgather": "allgather", "allreduce": "allreduce", "alltoall": "alltoall",
        "broadcast_c32": "broadcast ×32", "gather_c32": "gather ×32", "reduce_c32": "reduce ×32",
        "allgather_c4": "allgather ×4", "allreduce_c32": "allreduce ×32",
    }
    area = DATA["area"]
    trivial = {
        "base": ("hotspot 写、broadcast、gather、\nreduce、allreduce：\n前沿只有 off",),
    }
    for group, names, fname, shape, size in (
        ("base", ["uniform_read", "uniform_write", "hotspot_read", "allgather", "alltoall"],
         "pareto_base.png", (2, 3), (9.2, 5.6)),
        ("big", ["broadcast_c32", "gather_c32", "allgather_c4", "allreduce_c32"],
         "pareto_big.png", (1, 4), (10.5, 3.4)),
    ):
        rows, cols = shape
        fig, axes = plt.subplots(rows, cols, figsize=size, squeeze=False)
        for ax, sc in zip(axes.flat, names):
            ms = DATA["makespan"][sc]
            off = ms["off"]
            front = set(DATA["front"][sc])
            pts = []
            for s, v in ms.items():
                if v is None:
                    continue
                y = (v / off - 1) * 100
                on = s in front
                c = COLOR.get(s, LIGHT)
                ax.scatter(area[s], y, s=80 if on else 30, marker="D" if on else "o",
                           color=c, edgecolors="black" if on else "none", zorder=3)
                if on:
                    pts.append((area[s], y))
            ys = [(v / off - 1) * 100 for v in ms.values() if v is not None]
            lo, hi = min(ys), min(max(ys), 35)
            span = max(hi - lo, 2.0)
            labels = sorted((s for s in front if s != "off"), key=lambda s: ms[s])
            for k, s in enumerate(labels):
                y = (ms[s] / off - 1) * 100
                ty = lo + span * (0.12 + 0.2 * k)
                ax.annotate(NAME[s], (area[s], y), xytext=(area[s] + 0.35, ty),
                            fontsize=11, color=COLOR.get(s, GRAY), fontweight="bold", va="center",
                            arrowprops=dict(arrowstyle="-", color=COLOR.get(s, GRAY), lw=0.8),
                            bbox=dict(fc="white", ec="none", pad=0.5))
            front_line(ax, pts)
            ax.axhline(0, color=GRAY, lw=0.6)
            ax.axvline(1.3, color=AMBER, lw=0.8, ls=":")
            title = titles[sc] + ("（= reduce ×32）" if sc == "gather_c32" else "")
            ax.set_title(title, fontsize=13)
            ax.set_xlim(0.95, 2.75)
            pad = span * 0.12
            ax.set_ylim(lo - pad, hi + pad)
            ax.grid(alpha=0.2)
            ax.tick_params(labelsize=11)
            ax.set_xticks([1.0, 1.5, 2.0, 2.5])
        for ax in list(axes.flat)[len(names):]:
            ax.axis("off")
            ax.text(0.05, 0.5, trivial[group][0], fontsize=13, color=GRAY, va="center", transform=ax.transAxes)
        for ax in axes[-1]:
            ax.set_xlabel("面积代理", fontsize=11)
        if rows > 1:
            axes[0][0].set_xlabel("")
        for ax in axes[:, 0]:
            ax.set_ylabel("相对 off (%)", fontsize=11)
        from matplotlib.lines import Line2D
        handles = [Line2D([], [], marker="o", ls="", color=COLOR[k], label=NAME[k], ms=8)
                   for k in ("off", "srcfc", "itag_age", "itag_deficit", "etag_fc", "dbid")]
        handles.append(Line2D([], [], marker="o", ls="", color=LIGHT, label="其他", ms=8))
        handles.append(Line2D([], [], marker="D", ls="", color="white", markeredgecolor="black", label="前沿点", ms=8))
        handles.append(Line2D([], [], ls="--", color=RED, label="前沿"))
        handles.append(Line2D([], [], ls=":", color=AMBER, label="面积 1.3"))
        fig.tight_layout(rect=(0, 0.13 if rows == 1 else 0.07, 1, 1))
        fig.legend(handles=handles, loc="lower center", ncol=10, frameon=False, fontsize=11,
                   handletextpad=0.3, columnspacing=1.0)
        save(fig, fname)


def fig_front_count():
    scenes = DATA["scenes"]
    area = DATA["area"]
    order = ["itag_deficit", "dbid", "itag_age", "srcfc", "etag_fc", "deficit", "aimd_t20",
             "hat_t50", "ecn_t25", "tagwin"]
    base = [sum(s in DATA["front"][sc] for sc in scenes[:10]) for s in order]
    big = [sum(s in DATA["front"][sc] for sc in scenes[10:]) for s in order]
    fig, ax = plt.subplots(figsize=(7.6, 4.0))
    x = range(len(order))
    ax.bar(x, base, color=NAVY, label="10 个基础场景")
    ax.bar(x, big, bottom=base, color=TEAL, label="5 个加大数据量集合通信")
    ax.bar([0], [0], color="none", edgecolor=RED, hatch="//", lw=0, label="面积 ≥ 1.3（排除）")
    for i, s in enumerate(order):
        tot = base[i] + big[i]
        ok = area[s] < 1.3
        ax.text(i, tot + 0.12, f"{tot}", ha="center", fontsize=11, fontweight="bold")
        ax.text(i, -0.9, f"{area[s]:.2f}", ha="center", fontsize=9, color=TEAL if ok else RED)
        if not ok and tot:
            ax.bar(i, tot, color="none", edgecolor=RED, hatch="//", lw=0)
    ax.text(-0.75, -0.9, "面积", ha="right", fontsize=9, color=GRAY)
    ax.set_xticks(list(x))
    ax.set_xticklabels([NAME[s] for s in order], rotation=20)
    ax.set_ylim(-1.3, 6.2)
    ax.set_yticks(range(0, 7))
    ax.set_xlim(-1.2, len(order) - 0.4)
    ax.set_ylabel("进入 Pareto 前沿的场景数")
    ax.axhline(0, color="black", lw=0.6)
    ax.legend(frameon=False, loc="upper right")
    fig.tight_layout()
    save(fig, "front_count.png")


def fig_gain_heatmap():
    scenes = DATA["scenes"]
    rows = ["srcfc", "itag_age", "itag_deficit", "etag_fc"]
    labels = {
        "uniform_read": "均匀读", "uniform_write": "均匀写", "hotspot_read": "hs 读",
        "hotspot_write": "hs 写", "broadcast": "bcast", "gather": "gather", "reduce": "reduce",
        "allgather": "allgather", "allreduce": "allreduce", "alltoall": "alltoall",
        "broadcast_c32": "bcast×32", "gather_c32": "gather×32", "reduce_c32": "reduce×32",
        "allgather_c4": "allgather×4", "allreduce_c32": "allreduce×32",
    }
    mat = []
    for s in rows:
        mat.append([(DATA["makespan"][sc][s] / DATA["makespan"][sc]["off"] - 1) * 100 for sc in scenes])
    fig, ax = plt.subplots(figsize=(11.4, 3.25))
    im = ax.imshow(mat, cmap="RdYlGn_r", vmin=-12, vmax=12, aspect="auto")
    for i in range(len(rows)):
        for j in range(len(scenes)):
            v = mat[i][j]
            txt = "0" if abs(v) < 0.05 else f"{v:+.1f}".replace("-", "−")
            ax.text(j, i, txt, ha="center", va="center", fontsize=11,
                    color="white" if abs(v) > 8 else "black")
    ax.set_xticks(range(len(scenes)))
    ax.set_xticklabels([labels[s] for s in scenes], rotation=30, ha="right", fontsize=11)
    ax.set_yticks(range(len(rows)))
    ax.set_yticklabels(rows, fontsize=11)
    ax.axvline(9.5, color="black", lw=1.5)
    cb = fig.colorbar(im, ax=ax, fraction=0.02, pad=0.01)
    cb.set_label("相对 off (%)", fontsize=10)
    fig.tight_layout()
    save(fig, "gain_heatmap.png")


def fig_thr_eff():
    """Grouped-style bars: wait before tagging vs last-window inject success."""
    fig, ax = plt.subplots(figsize=(5.8, 3.8))
    labels = ["100%", "50%", "25%", "10%"]
    # 128 × rate; 10% is 12.8 and rounds to 13.
    waits = [128, 64, 32, 13]
    x = list(range(len(labels)))
    ax.bar(x, waits, color=PURPLE, width=0.62, zorder=2)
    for i, v in enumerate(waits):
        ax.text(i, v + 8, str(v), ha="center", va="bottom", fontsize=13,
                color=PURPLE, fontweight="bold", zorder=4)
    ax.axhline(128, color=GRAY, lw=1.6, ls="--", zorder=3)
    ax.axhline(256, color=TEAL, lw=1.6, ls="-.", zorder=3)
    ax.text(3.42, 136, "基线 i-tag：固定 128 拍", ha="right", va="bottom",
            fontsize=11, color=GRAY)
    ax.text(3.42, 262, "itag_age：固定 256 拍", ha="right", va="bottom",
            fontsize=11, color=TEAL)
    ax.set_xlim(-0.55, 3.55)
    ax.set_ylim(0, 330)
    ax.set_xticks(x)
    ax.set_xticklabels(labels, fontsize=12)
    ax.set_xlabel("上一窗口（64 拍）本 CS 的注入成功率", fontsize=12)
    ax.set_ylabel("打 i-tag 前要等的拍数", fontsize=12)
    ax.tick_params(axis="y", labelsize=11)
    ax.grid(axis="y", alpha=0.25, zorder=0)
    fig.tight_layout()
    save(fig, "thr_eff.png")


def fig_itag_timeline():
    """Space-time view of one ring: a tagged slot is reserved after its flit leaves."""
    fig, ax = plt.subplots(figsize=(7.2, 4.0))
    n = 8
    period = 16
    # Slot trajectory: position = (t / 2) mod n.
    t0, tag_cs, eject_cs = 2, 1, 5
    ts = [t / 4 for t in range(0, 4 * 36)]
    for k, off in enumerate([0, 2, 4, 6]):
        xs, ys = [], []
        for t in ts:
            pos = ((t + off) / 2) % n
            if xs and pos < ys[-1]:
                ax.plot(xs, ys, color=LIGHT, lw=1)
                xs, ys = [], []
            xs.append(t)
            ys.append(pos)
        ax.plot(xs, ys, color=LIGHT, lw=1)
    # Highlighted slot passes CS1 at t=2 (tag), CS5 at t=10 (eject), returns CS1 at t=18.
    seg = [(2, 1), (10, 5)]
    ax.plot([2, 10], [1, 5], color=NAVY, lw=3, label="槽内有他人 flit")
    ax.plot([10, 16], [5, 8], color=TEAL, lw=3, ls="--", label="flit 已弹出，槽保留（空）")
    ax.plot([16, 18], [0, 1], color=TEAL, lw=3, ls="--")
    ax.plot([18, 26], [1, 5], color=AMBER, lw=3, label="本 CS 的 flit 注入该槽")
    ax.scatter([2], [1], s=140, marker="*", color=RED, zorder=5)
    ax.annotate("CS1 等待超过阈值\n给经过的满槽打 i-tag", xy=(2, 1), xytext=(0.4, 5.2), fontsize=10.5,
                arrowprops=dict(arrowstyle="->", color=RED), color=RED,
                bbox=dict(fc="white", ec="none", pad=1))
    ax.scatter([10], [5], s=80, color=NAVY, zorder=5)
    ax.annotate("到达目的 CS5 弹出", xy=(10, 5), xytext=(11, 3.6), fontsize=10.5,
                arrowprops=dict(arrowstyle="->", color=NAVY), color=NAVY,
                bbox=dict(fc="white", ec="none", pad=1))
    ax.annotate("途经 CS6、7、0\n其他 CS 不得占用", xy=(13, 6.5), xytext=(19.5, 6.9), fontsize=10.5,
                arrowprops=dict(arrowstyle="->", color=TEAL), color=TEAL,
                bbox=dict(fc="white", ec="none", pad=1))
    ax.scatter([18], [1], s=80, color=AMBER, zorder=5)
    ax.annotate("绕回 CS1 注入", xy=(18, 1), xytext=(20.5, 0.1), fontsize=10.5,
                arrowprops=dict(arrowstyle="->", color=AMBER), color="#9A6A1F",
                bbox=dict(fc="white", ec="none", pad=1))
    ax.set_xlim(0, 28)
    ax.set_ylim(-0.3, n + 0.3)
    ax.set_yticks(range(n))
    ax.set_yticklabels([f"CS{i}" for i in range(n)])
    ax.set_xlabel("时间（NoC 拍，示意）")
    ax.set_ylabel("环上位置")
    ax.legend(frameon=True, framealpha=1, edgecolor="none", loc="upper center",
              bbox_to_anchor=(0.5, -0.16), ncol=3, fontsize=10)
    ax.grid(alpha=0.15)
    fig.tight_layout()
    save(fig, "itag_timeline.png")


def fig_area():
    area = DATA["area"]
    n_hw = 7800
    methods = [
        ("项目代理\n（Pareto 用）", {
            "off": 1.0, "srcfc": area["srcfc"], "itag_age": area["itag_age"],
            "itag_deficit": area["itag_deficit"]}),
        ("周期级细化\n（原范围）", {
            "off": 1.0, "srcfc": 1.0864, "itag_age": 1.01008, "itag_deficit": 1.01344}),
        ("增量·全部署\n7800 highway", {
            "off": 1.0, "srcfc": 1.0864,
            "itag_age": 1 + n_hw * 2 / 1e5,
            "itag_deficit": 1 + n_hw * 30 / 1e5}),
    ]
    raw = HERE / "scope_raw.json"
    if raw.exists():
        sc = json.loads(raw.read_text())["area"]
        methods.append((f"增量·仅 top\n2592 highway", {
            "off": 1.0, "srcfc": 1.0864,
            "itag_age": sc["itag_age"]["top"], "itag_deficit": sc["itag_deficit"]["top"]}))
    names = ["off", "srcfc", "itag_age", "itag_deficit"]
    fig, ax = plt.subplots(figsize=(7.4, 4.3))
    w = 0.2
    for k, s in enumerate(names):
        xs = [i + (k - 1.5) * w for i in range(len(methods))]
        vals = [m[1][s] for m in methods]
        ax.bar(xs, [v - 1 for v in vals], width=w, bottom=1, color=COLOR[s], label=s)
        for x, v in zip(xs, vals):
            if v >= 1.1:
                ty = 1.36 if 1.2 < v < 1.36 else v + 0.04
                ax.text(x, ty, f"{v:.2f}", ha="center", fontsize=11)
    ax.axhline(1.3, color=RED, ls="--", lw=1)
    ax.text(-0.45, 1.24, "面积门限 1.3", color=RED, fontsize=10, ha="left")
    ax.set_xticks(range(len(methods)))
    ax.set_xticklabels([m[0] for m in methods], fontsize=10)
    ax.set_ylabel("面积（无额外状态 = 1）", fontsize=11)
    ax.set_ylim(0.98, 3.7)
    ax.tick_params(labelsize=11)
    ax.legend(frameon=False, ncol=4, loc="upper left", fontsize=11)
    ax.grid(axis="y", alpha=0.25)
    fig.tight_layout()
    save(fig, "area.png")


def fig_topology():
    # Pass 1 redesign: fewer words, larger fonts (the picture is shown ~4.5 in wide on slide 3).
    fig, ax = plt.subplots(figsize=(6.6, 3.5))
    ax.set_xlim(0, 20)
    ax.set_ylim(0, 10.2)
    ax.axis("off")
    ax.text(10, 9.75, "Top die ×12：每颗 2 条 H 环（21 CS，2.5 GHz），20 AIC 端口 + 16 COC 端口",
            ha="center", fontsize=9.6, color=TEAL, fontweight="bold")
    for g, (x0, bot, tops) in enumerate(((0.3, 0, range(1, 7)), (10.4, 7, range(8, 14)))):
        ax.add_patch(FancyBboxPatch((x0, 0.3), 9.3, 3.4, boxstyle="round,pad=0.05",
                                    fc="#E8EEF5", ec=NAVY, lw=1.5))
        ax.text(x0 + 4.65, 3.05, f"Bottom die {bot}", ha="center", fontsize=12, fontweight="bold", color=NAVY)
        ax.text(x0 + 4.65, 2.2, "28 环（12 H + 16 V），1.8 GHz", ha="center", fontsize=9.6)
        ax.text(x0 + 4.65, 1.4, "96 HA · 48 条 3DIO 链路", ha="center", fontsize=9.6)
        ax.text(x0 + 4.65, 0.7, "每条链路 = H 环口 + V 环口，共用一个 Mux", ha="center", fontsize=8.6, color=GRAY)
        for k, t in enumerate(tops):
            x = x0 + 0.1 + k * 1.52
            ax.add_patch(FancyBboxPatch((x, 7.1), 1.3, 2.0, boxstyle="round,pad=0.04",
                                        fc="white", ec=TEAL, lw=1.3))
            ax.text(x + 0.65, 8.1, f"T{t}", ha="center", va="center", fontsize=11, fontweight="bold", color=TEAL)
            for j in range(8):
                xx = x + 0.14 + j * 0.145
                ax.plot([xx, xx], [3.75, 7.05], color=AMBER, lw=1.0, alpha=0.9)
        ax.text(x0 + 4.65, 6.0, "每颗 top 8 条 3DIO Mux 链路", ha="center", va="center", fontsize=9.6,
                color="#9A6A1F", bbox=dict(fc="white", ec="none", pad=1.5))
    ax.text(10, 4.7, "共 96 条链路\n每条每方向 80 B/ns", ha="center", va="center", fontsize=10,
            color=NAVY, fontweight="bold", bbox=dict(fc="white", ec=NAVY, lw=0.8, pad=2))
    save(fig, "topology.png")


# ---------------------------------------------------------------- pass 2b: collective heatmap + selection scatter
# (all numbers come from coll_v3.json / robust_v3.json / data_v3.json / dstwin_sweep_v3.json)
def _j(name):
    return json.loads((HERE / name).read_text())


# display name -> (coll_v3 config, data_v3 scheme or None)
SCHEME_ROWS = [
    ("srcfc", "srcfc"), ("deficit", "deficit"), ("aimd", "aimd_t20"), ("hat", "hat_t50"), ("ecn", "ecn_t25"),
    ("tagwin", "tagwin"), ("dbid", "dbid"), ("itag_age", "itag_age"), ("itag_deficit", "itag_deficit"),
    ("etag_fc", "etag_fc"), ("dstwin8", "w8"), ("dstwin12", "rec"), ("dstwin16", "w16"), ("la16", "la16"),
]


def fig_coll_heat():
    """Heatmap: collective scene x scheme, % vs off (paired mean over jitter seeds, n=1 for 9 schemes)."""
    from matplotlib.colors import LinearSegmentedColormap
    cv = _j("coll_v3.json")
    scenes = cv["collective_scenes"]
    lab = {"broadcast": "broadcast", "gather": "gather", "reduce": "reduce", "allgather": "allgather",
           "allreduce": "allreduce", "alltoall": "alltoall", "allgather_c4": "allgather×4"}
    cmap = LinearSegmentedColormap.from_list("tr", [TEAL, "#F7F9FB", RED])
    vlim = 20.0
    ncol = len(scenes) + 2
    nrow = len(SCHEME_ROWS)
    fig, ax = plt.subplots(figsize=(6.1, 3.75))
    for i, (disp, cfg) in enumerate(SCHEME_ROWS):
        n = max(cv["scenes"][sc]["schemes"][cfg]["n"] for sc in scenes)
        single = n < 3
        sm = cv["summary"][cfg]["vs_off"]
        vals = [cv["scenes"][sc]["schemes"][cfg]["vs_off"]["mean_pct"] for sc in scenes] + [sm["geomean_pct"], sm["worst_pct"]]
        for j, v in enumerate(vals):
            x = j + (0.35 if j >= len(scenes) else 0)           # gap before the two summary columns
            vv = max(-vlim, min(vlim, v))
            col = cmap((vv + vlim) / (2 * vlim))
            ax.add_patch(Rectangle((x, i), 1, 1, fc=col, ec="white", lw=1.2, alpha=0.55 if single else 1.0))
            txt = "0" if abs(v) < 0.05 else f"{v:+.1f}".replace("-", "−")
            ax.text(x + 0.5, i + 0.5, txt, ha="center", va="center", fontsize=7.2,
                    color="white" if (abs(v) > 13 and not single) else "black",
                    fontweight="bold" if j >= len(scenes) else "normal", style="italic" if single else "normal")
    ax.set_xlim(0, ncol + 0.35)
    ax.set_ylim(nrow, 0)
    ax.set_xticks([j + 0.5 + (0.35 if j >= len(scenes) else 0) for j in range(ncol)])
    ax.set_xticklabels([lab[s] for s in scenes] + ["几何平均", "最差场景"], rotation=28, ha="right", fontsize=8)
    ns = [max(cv["scenes"][sc]["schemes"][cfg]["n"] for sc in scenes) for _, cfg in SCHEME_ROWS]
    ax.set_yticks([i + 0.5 for i in range(nrow)])
    ax.set_yticklabels([f"{d}  n={n}" for (d, _), n in zip(SCHEME_ROWS, ns)], fontsize=8)
    for t, (d, _) in zip(ax.get_yticklabels(), SCHEME_ROWS):
        if d.startswith("dstwin") or d == "la16":
            t.set_color(TEAL)
            t.set_fontweight("bold")
    ax.axhline(10, color=NAVY, lw=1.2)        # pareto4 schemes above, window schemes below
    ax.tick_params(length=0)
    for sp in ax.spines.values():
        sp.set_visible(False)
    fig.tight_layout(pad=0.3)
    save(fig, "coll_heat.png")


def fig_select():
    """Decision chart: x = collective geomean % vs off, y = hotspot-read % vs the same-port control."""
    rb = _j("robust_v3.json")
    cv = _j("coll_v3.json")
    d3 = _j("data_v3.json")
    sw = _j("dstwin_sweep_v3.json")
    S = rb["four_ops"]["hotspot_read"]["schemes"]
    off_s0 = d3["makespan"]["hotspot_read"]["off"]

    def coll(cfg):
        return cv["summary"][cfg]["vs_off"]

    pts = {}
    for disp, cfg in [("srcfc", "srcfc"), ("itag_age", "itag_age"), ("itag_deficit", "itag_deficit"),
                      ("etag_fc", "etag_fc"), ("dstwin12", "rec"), ("la16", "la16")]:
        pts[disp] = (coll(cfg)["geomean_pct"], S[cfg]["vs_off"]["mean_pct"], coll(cfg)["worst_pct"], True)
    for disp, sch in [("deficit", "deficit"), ("aimd", "aimd_t20"), ("hat", "hat_t50"), ("ecn", "ecn_t25"),
                      ("tagwin", "tagwin"), ("dbid", "dbid")]:
        pts[disp] = (coll(sch)["geomean_pct"], (d3["makespan"]["hotspot_read"][sch] / off_s0 - 1) * 100, coll(sch)["worst_pct"], False)
    for disp, cfg, key in [("dstwin8", "w8", "off_dw8"), ("dstwin16", "w16", "off_dw16")]:   # four-op: port-0 seed-0 sweep
        y = (sw["scenes"]["hotspot_read"][key]["makespan"] / sw["scenes"]["hotspot_read"]["off"]["makespan"] - 1) * 100
        pts[disp] = (coll(cfg)["geomean_pct"], y, coll(cfg)["worst_pct"], False)

    fig, ax = plt.subplots(figsize=(5.2, 3.7))
    xmax = 26
    ax.axhline(0, color=GRAY, lw=0.7)
    ax.axvline(0, color=GRAY, lw=0.7)
    ax.text(-2.8, -60.5, "← 集合通信更快", fontsize=7, color=GRAY, va="bottom")
    ax.text(xmax - 0.3, -60.5, "更慢 →", fontsize=7, color=GRAY, va="bottom", ha="right")
    ax.text(xmax - 0.3, -14, "下方 = hotspot 读更快", fontsize=7, color=GRAY, va="bottom", ha="right")
    col = {"srcfc": AMBER, "deficit": AMBER, "aimd": AMBER, "hat": AMBER, "ecn": AMBER, "tagwin": GRAY, "dbid": "#3B82F6",
           "itag_age": TEAL, "itag_deficit": PURPLE, "etag_fc": "#B45A4A", "dstwin8": NAVY, "dstwin12": NAVY, "dstwin16": NAVY, "la16": RED}
    for name, (x, y, worst, multi) in pts.items():
        c = col[name]
        ax.plot([x, min(worst, xmax)], [y, y], color=c, lw=1.0, alpha=0.5, zorder=1)
        ax.plot([min(worst, xmax)], [y], marker="|", color=c, ms=5, alpha=0.7, zorder=1)
        ax.scatter([x], [y], s=70 if name == "la16" else 34, marker="*" if name == "la16" else "o",
                   facecolor=c if multi else "white", edgecolor=c, lw=1.4, zorder=3)
    ax.scatter([0], [0], s=34, marker="s", facecolor="white", edgecolor=GRAY, lw=1.4, zorder=3)

    def lab(name, text, tx, ty, ha="left"):
        x, y = pts[name][0], pts[name][1]
        ax.annotate(text, (x, y), xytext=(tx, ty), fontsize=7.5, color=col[name], ha=ha, va="center",
                    arrowprops=dict(arrowstyle="-", color=col[name], lw=0.5, shrinkA=1, shrinkB=3),
                    fontweight="bold" if name == "la16" else "normal")
    w8worst = pts["dstwin8"][2]
    lab("la16", "la16", -2.7, -37.5)
    lab("dstwin16", "dstwin16", 1.5, -55.5)
    lab("dstwin12", "dstwin12", 5.0, -37.5)
    lab("dstwin8", f"dstwin8（最差 +{w8worst:.1f}% →）", 11.0, -37.5)
    lab("srcfc", "srcfc", 6.0, 13.5)
    lab("deficit", "deficit / aimd / hat / ecn（4 点重合）", -2.7, 16.0)
    lab("dbid", "dbid", 13.5, 4.5)
    lab("itag_age", "itag_age", 7.5, 4.5)
    lab("itag_deficit", "itag_deficit", 4.0, -10.5)
    lab("etag_fc", "etag_fc", 7.5, -4.0)
    ax.annotate("off / tagwin", (0, 0), xytext=(7.5, -8.0), fontsize=7.5, color=GRAY, ha="left", va="center",
                arrowprops=dict(arrowstyle="-", color=GRAY, lw=0.5, shrinkA=1, shrinkB=3))
    ax.set_xlim(-3, xmax)
    ax.set_ylim(-62, 19)
    ax.set_xlabel("集合通信 7 场景几何平均，相对 off（%）；横线到 | = 最差场景", fontsize=8)
    ax.set_ylabel("hotspot 读，相对同端口对照（%）", fontsize=8)
    ax.tick_params(labelsize=8)
    ax.scatter([], [], s=34, facecolor=GRAY, edgecolor=GRAY, label="hotspot 读 n=3 多种子（配对）")
    ax.scatter([], [], s=34, facecolor="white", edgecolor=GRAY, label="hotspot 读单种子（种子 0）")
    ax.legend(frameon=False, loc="center right", bbox_to_anchor=(1.0, 0.36), fontsize=7, handletextpad=0.2, borderaxespad=0.1)
    fig.tight_layout(pad=0.3)
    save(fig, "select_scatter.png")


# ---------------------------------------------------------------- pass 2c-1: la16 principle / result / ablation
# Numbers: coll_v3.json, robust_v3.json, dstwin_sweep_v3.json, la_abl_v3.json (schematic panels carry no data).
def fig_la_idea():
    """Schematic: dstwin head-of-line blocking vs la16 lookahead (no data; W/L are the configured values)."""
    from matplotlib.patches import FancyBboxPatch, Rectangle
    LINK = {"A": RED, "B": TEAL, "C": AMBER, "D": NAVY}
    seq = ["A", "A", "B", "A", "C", "B", "D", "A"]
    fill = {"A": "#F8E5E1", "B": "#E3F2F2", "C": "#FBF0DF", "D": "#E8EEF5"}
    fig, axs = plt.subplots(1, 2, figsize=(9.1, 2.55))
    bw, gap, x0, y0, bh = 9.2, 1.3, 3.0, 29.0, 9.0
    meters_x = {"A": 3.0, "B": 27.0, "C": 51.0, "D": 75.0}
    for k, ax in enumerate(axs):
        la = k == 1
        ax.set_xlim(0, 100)
        ax.set_ylim(0, 60)
        ax.axis("off")
        ax.text(1.5, 59.5, "la16：越过队头，发首个有空位的请求" if la else "dstwin：队头链路窗口已满 → 整个端口停发",
                fontsize=9.5, fontweight="bold", color=RED if la else NAVY, va="top")
        ax.text(1.5, 53.5, "core 的待发队列（计划顺序）：每格 = 一笔读，字母 = 目的 3DIO 链路", fontsize=7.8, color=GRAY, va="top")
        for i, lk in enumerate(seq):
            x = x0 + i * (bw + gap)
            blocked_la = la and i in (0, 1)
            chosen = la and i == 2
            dim = (not la) and i > 0
            ax.add_patch(FancyBboxPatch((x, y0), bw, bh, boxstyle="round,pad=0.0,rounding_size=1.0",
                                        fc=fill[lk], ec=LINK[lk], lw=2.4 if chosen else 1.2,
                                        ls="--" if blocked_la else "-", alpha=0.45 if dim else 1.0))
            ax.text(x + bw / 2, y0 + bh * 0.68, f"#{i + 1}", ha="center", va="center", fontsize=7.8, color="#9CA3AF" if dim else GRAY)
            ax.text(x + bw / 2, y0 + bh * 0.30, lk, ha="center", va="center", fontsize=10, fontweight="bold",
                    color="#9CA3AF" if dim else LINK[lk])
        ax.text(x0 + bw / 2, y0 + bh + 1.0, "队头", ha="center", va="bottom", fontsize=7.8, color=NAVY, fontweight="bold")
        for lk, mx in meters_x.items():
            frac = {"A": 1.0, "B": 0.35, "C": 0.2, "D": 0.0}[lk]
            ax.add_patch(Rectangle((mx, 10.0), 21.0, 5.0, fc="white", ec=GRAY, lw=0.9))
            if frac > 0:
                ax.add_patch(Rectangle((mx, 10.0), 21.0 * frac, 5.0, fc=LINK[lk], ec="none", alpha=0.85))
            ax.text(mx + 10.5, 8.3, f"链路 {lk}：已满" if lk == "A" else f"链路 {lk}：有空位", ha="center", va="top",
                    fontsize=7.8, color=LINK[lk], fontweight="bold" if lk == "A" else "normal")
        ax.text(1.5, 1.8, "底部 = 每核每链路的在途读计数（示意，非实测）；满 = 在途达到窗口 W", fontsize=7.4, color=GRAY, va="center")
        if not la:
            ax.annotate("", xy=(meters_x["A"] + 6, 15.3), xytext=(x0 + bw / 2, y0 - 0.8),
                        arrowprops=dict(arrowstyle="-|>", color=RED, lw=1.4, shrinkA=0, shrinkB=0))
            ax.text(18, 25.2, "× 队头 #1 的链路 A 在途已达 W，不能发", fontsize=8.2, color=RED, fontweight="bold", va="center")
            ax.text(18, 20.6, "#2–#8 一并被挡住，即使 #3、#6（链路 B）、#5（C）、#7（D）有空位", fontsize=7.6, color=GRAY, va="center")
        else:
            xs, xe = x0, x0 + 8 * bw + 7 * gap
            ax.plot([xs, xs, xe, xe], [y0 + bh + 4.6, y0 + bh + 5.8, y0 + bh + 5.8, y0 + bh + 4.6], color=NAVY, lw=1.1)
            ax.text((xs + xe) / 2, y0 + bh + 6.4, "前瞻窗口：队头起向后 ≤ L 项（L=16；图中只画 8 项）", ha="center", va="bottom",
                    fontsize=7.8, color=NAVY, fontweight="bold")
            ax.text(x0 + bw / 2, y0 - 1.4, "跳过", ha="center", va="top", fontsize=7.6, color=RED)
            ax.text(x0 + 1.0 * (bw + gap) + bw / 2, y0 - 1.4, "跳过", ha="center", va="top", fontsize=7.6, color=RED)
            ax.text(x0 + 2.0 * (bw + gap) + bw / 2, y0 - 1.4, "发出", ha="center", va="top", fontsize=8.0, color=TEAL, fontweight="bold")
            ax.annotate("", xy=(meters_x["B"] + 8, 15.3), xytext=(x0 + 2 * (bw + gap) + bw / 2, y0 - 6.0),
                        arrowprops=dict(arrowstyle="-|>", color=TEAL, lw=1.5, shrinkA=0, shrinkB=0))
            ax.text(40, 21.0, "首个目的链路有空位的项发出，被跳过的项保持原序", fontsize=7.8, color=TEAL, va="center", fontweight="bold")
    fig.subplots_adjust(left=0.0, right=1.0, top=1.0, bottom=0.0, wspace=0.0)
    save(fig, "la_idea.png")


def fig_la_result():
    """Per-collective-scene paired % vs off (jitter seeds as dots, bar = mean): dstwin12 vs la16 (coll_v3.json)."""
    cv = _j("coll_v3.json")
    scenes = cv["collective_scenes"]
    lab = {"broadcast": "broadcast", "gather": "gather", "reduce": "reduce", "allgather": "allgather",
           "allreduce": "allreduce", "alltoall": "alltoall", "allgather_c4": "allgather×4"}
    fig, ax = plt.subplots(figsize=(3.6, 1.9))
    ypos = {sc: i for i, sc in enumerate(scenes)}
    for off, cfg, c, name in [(-0.17, "rec", NAVY, "dstwin12"), (0.17, "la16", RED, "la16")]:
        for sc in scenes:
            p = cv["scenes"][sc]["schemes"][cfg]["vs_off"]
            y = ypos[sc] + off
            ax.barh(y, p["mean_pct"], height=0.3, color=c, alpha=0.75, zorder=2)
            ax.scatter(list(p["per_seed_pct"].values()), [y] * len(p["per_seed_pct"]), s=9, color=c, edgecolor="white",
                       lw=0.4, zorder=3)
    ax.axvline(0, color=GRAY, lw=0.8)
    ax.set_yticks(range(len(scenes)))
    ax.set_yticklabels([lab[s] for s in scenes], fontsize=8)
    ax.invert_yaxis()
    ax.set_xlabel("相对 off（%），条 = 3 个 jitter 种子的配对均值，点 = 单个种子", fontsize=7.4)
    ax.tick_params(axis="x", labelsize=8)
    from matplotlib.patches import Patch
    ax.legend(handles=[Patch(color=NAVY, alpha=0.75, label="dstwin12"), Patch(color=RED, alpha=0.75, label="la16")],
              frameon=False, fontsize=8, loc="lower right", handlelength=1.2, bbox_to_anchor=(1.0, 0.18))
    for sp in ("left",):
        ax.spines[sp].set_visible(False)
    ax.tick_params(axis="y", length=0)
    fig.tight_layout(pad=0.3)
    save(fig, "la_result.png")


def fig_param_w():
    """Window-size panels: (a) seed-0 W sweep of reads, port 0 (dstwin_sweep_v3.json); (b) collectives vs W (coll_v3.json)."""
    sw = _j("dstwin_sweep_v3.json")
    cv = _j("coll_v3.json")
    fig, (a, b) = plt.subplots(1, 2, figsize=(9.1, 1.62), gridspec_kw={"width_ratios": [1.15, 1.0]})
    clip = 50.0
    for op, c, name in [("uniform_read", NAVY, "均匀读"), ("hotspot_read", RED, "hotspot 读")]:
        base0 = sw["scenes"][op]["off"]["makespan"]
        pts = [(w, (m / base0 - 1) * 100) for w, m in sw["w_sweep"][op]["off_dw"]]
        xs = [w for w, _ in pts]
        ys = [max(-100, min(clip, v)) for _, v in pts]
        a.plot(xs, ys, marker="o", ms=3.2, lw=1.3, color=c, label=name)
        for w, v in pts:
            if v > clip:
                a.annotate(f"W={w}: {v:+.0f}%", (w, clip), xytext=(w * 1.12, clip - 7), fontsize=6.8, color=c, va="top")
    hr = sw["scenes"]["hotspot_read"]
    for key, w, mk, name in [("rec", 12, "s", "dstwin12（port 1）"), ("la16", 16, "*", "la16（port 1）")]:
        v = (hr[key]["makespan"] / hr["offp1"]["makespan"] - 1) * 100
        a.scatter([w], [v], marker=mk, s=40 if mk == "*" else 22, color=RED if key == "la16" else NAVY, zorder=4,
                  edgecolor="white", lw=0.5, label=name)
    a.axhline(0, color=GRAY, lw=0.7)
    a.set_xscale("log", base=2)
    a.set_xticks([2, 4, 8, 12, 16, 32])
    a.set_xticklabels(["2", "4", "8", "12", "16", "32"], fontsize=8)
    a.set_ylim(-60, clip + 38)
    a.set_xlabel("读窗口 W", fontsize=8, labelpad=1)
    a.set_ylabel("相对 off（%）", fontsize=8)
    a.tick_params(axis="y", labelsize=8)
    a.set_title("(a) 四操作读：W 扫描（port 0 整核阻塞，种子 0，单样本）", fontsize=8.6, loc="left")
    a.legend(frameon=False, fontsize=7.2, loc="upper right", ncol=2, handletextpad=0.3, columnspacing=0.8, labelspacing=0.2)
    rows = [("W=8\nL=0", "w8"), ("W=12\nL=0", "rec"), ("W=16\nL=0", "w16"), ("W=16\nL=16\n(la16)", "la16")]
    xs = range(len(rows))
    for i, (_, cfg) in enumerate(rows):
        s = cv["summary"][cfg]["vs_off"]
        col = RED if cfg == "la16" else NAVY
        b.bar(i, s["geomean_pct"], width=0.5, color=col, alpha=0.6)
        b.scatter([i], [s["worst_pct"]], marker="D", s=16, color=col, zorder=3, edgecolor="white", lw=0.4)
        g, w = s["geomean_pct"], s["worst_pct"]
        b.text(i, g + (1.2 if g >= 0 else -1.2), f"{g:+.1f}".replace("-", "−"), fontsize=7.8, color=col, ha="center",
               va="bottom" if g >= 0 else "top", fontweight="bold")
        b.text(i, w + 2.2, f"{w:+.1f}".replace("-", "−"), fontsize=7.8, color=col, ha="center", va="bottom")
    b.axhline(0, color=GRAY, lw=0.7)
    b.set_xticks(list(xs))
    b.set_xticklabels([r for r, _ in rows], fontsize=7.4)
    b.set_ylim(-9, 56)
    b.set_xlim(-0.95, 3.95)
    b.tick_params(axis="y", labelsize=8)
    b.set_title("(b) 集合通信 7 场景（n=3，port 1）：条 = 几何平均，◆ = 最差场景（%）", fontsize=8.6, loc="left")
    fig.tight_layout(pad=0.3, w_pad=1.2)
    save(fig, "param_w.png")


def _la_cells():
    """Reference rows (existing robust/coll data) + ablation rows, each cell {pct, n, exp, seeds[]} (null tolerant)."""
    import os
    la = json.loads(Path(os.environ.get("LA_ABL_JSON", str(HERE / "la_abl_v3.json"))).read_text())
    rb, cv = _j("robust_v3.json"), _j("coll_v3.json")
    scenes = la["scenes"]
    exp = {}
    for sc in scenes:
        miss = sum(1 for r in la.get("ref_missing", []) if r["scene"] == sc)
        exp[sc] = len(la["expected_seeds"][sc]) - miss

    def ref_row(cfg):
        row = {}
        for sc in scenes:
            if sc in ("hotspot_read", "uniform_read"):
                p = rb["four_ops"][sc]["schemes"][cfg]["vs_off"]
            else:
                p = cv["scenes"][sc]["schemes"][cfg]["vs_off"]
            row[sc] = {"pct": p["mean_pct"], "n": p["n"], "exp": exp[sc], "seeds": list((p.get("per_seed_pct") or {}).values())}
        return row

    def abl_row(cfg):
        row = {}
        for sc in scenes:
            c = la["cells"][cfg][sc]
            row[sc] = {"pct": c["mean_pct"], "n": c["n_paired"], "exp": exp[sc], "seeds": list((c.get("per_seed_pct") or {}).values())}
        return row

    def summ(row):
        v = [x for c in row.values() for x in c["seeds"]]
        return (sum(v) / len(v), max(v), len(v)) if v else (None, None, 0)

    rows = [("dstwin12\nW=12, L=0（既有）", ref_row("rec")), ("la16\nW=16, L=16（既有）", ref_row("la16"))]
    names = {"w16L0": "W=16, L=0（仅窗口）", "w16L4": "W=16, L=4", "w16L8": "W=16, L=8", "w16L16": "W=16, L=16（= la16）",
             "w12L16": "W=12, L=16", "w8L16": "W=8, L=16"}
    for cfg in ["w16L0", "w16L4", "w16L8", "w16L16", "w12L16", "w8L16"]:
        rows.append((names[cfg] if cfg != "w16L16" else names[cfg], abl_row(cfg)))
    return la, scenes, rows, summ


def fig_la_abl():
    """Ablation heatmap: rows = (W, L) configs, columns = scenes + overall; null tolerant ('待定' when no cell finished)."""
    import os
    from matplotlib.colors import LinearSegmentedColormap
    la, scenes, rows, summ = _la_cells()
    lab = {"hotspot_read": "hotspot 读", "uniform_read": "均匀读", "allgather_c4": "allgather×4", "gather": "gather",
           "alltoall": "alltoall", "allgather": "allgather", "allreduce": "allreduce"}
    cmap = LinearSegmentedColormap.from_list("tr", [TEAL, "#F7F9FB", RED])
    vlim = 20.0
    ncol = len(scenes) + 2
    fig, ax = plt.subplots(figsize=(9.1, 2.3))
    for i, (name, row) in enumerate(rows):
        pend_row = False
        vals = [row[sc] for sc in scenes]
        m, w, n = summ(row)
        vals += [{"pct": m, "n": n, "exp": sum(row[sc]["exp"] for sc in scenes), "seeds": []},
                 {"pct": w, "n": n, "exp": sum(row[sc]["exp"] for sc in scenes), "seeds": []}]
        for j, c in enumerate(vals):
            x = j + (0.3 if j >= len(scenes) else 0)
            summary_col = j >= len(scenes)
            if c["pct"] is None:
                ax.add_patch(Rectangle((x, i), 1, 1, fc="#EEF1F5", ec="white", lw=1.2, hatch="////", alpha=0.9))
                ax.text(x + 0.5, i + 0.38, "待定", ha="center", va="center", fontsize=7.8, color=GRAY)
                ax.text(x + 0.5, i + 0.76, f"{c['n']}/{c['exp']}", ha="center", va="center", fontsize=6.8, color=GRAY)
                continue
            vv = max(-vlim, min(vlim, c["pct"]))
            partial = (not summary_col) and c["n"] < c["exp"]
            ax.add_patch(Rectangle((x, i), 1, 1, fc=cmap((vv + vlim) / (2 * vlim)), ec="white", lw=1.2, alpha=0.55 if partial else 1.0))
            txt = "0" if abs(c["pct"]) < 0.05 else f"{c['pct']:+.1f}".replace("-", "−")
            ax.text(x + 0.5, i + 0.38, txt, ha="center", va="center", fontsize=8.2,
                    color="white" if abs(c["pct"]) > 13 and not partial else "black",
                    fontweight="bold" if summary_col else "normal", style="italic" if partial else "normal")
            ax.text(x + 0.5, i + 0.76, f"n={c['n']}/{c['exp']}" if not summary_col else f"{c['n']}格",
                    ha="center", va="center", fontsize=6.8, color="white" if abs(c["pct"]) > 13 and not partial else GRAY)
    ax.set_xlim(0, ncol + 0.3)
    ax.set_ylim(len(rows), 0)
    ax.set_xticks([j + 0.5 + (0.3 if j >= len(scenes) else 0) for j in range(ncol)])
    ax.set_xticklabels([lab[s] for s in scenes] + ["23 格均值", "最差格"], fontsize=8)
    ax.xaxis.tick_top()
    ax.set_yticks([i + 0.5 for i in range(len(rows))])
    ax.set_yticklabels([r[0].replace("\n", " ") for r in rows], fontsize=8)
    for t in ax.get_yticklabels():
        if "la16" in t.get_text() or "L=16" in t.get_text() and "既有" not in t.get_text():
            pass
    ax.axhline(2, color=NAVY, lw=1.3)
    ax.axhline(5, color=GRAY, lw=0.9, ls="--")
    ax.tick_params(length=0)
    for sp in ax.spines.values():
        sp.set_visible(False)
    done = la["completeness"]["ok"]
    ax.text(ncol + 0.3, len(rows) + 0.28, f"消融批 {done}/{la['completeness']['expected']} 个作业完成；灰斜线格 = 尚无数据（待定）；斜体 = 部分种子",
            ha="right", va="top", fontsize=7.2, color=GRAY)
    fig.tight_layout(pad=0.3)
    out = os.environ.get("LA_ABL_PNG")
    if out:
        fig.savefig(out, dpi=200, bbox_inches="tight", facecolor="white")
        plt.close(fig)
    else:
        save(fig, "la_abl.png")


def main():
    # `make_figs.py topology` rebuilds only the named figures (pass 1 of the rebuild only changes topology;
    # the data-dependent figures are regenerated in pass 2).
    only = [a for a in sys.argv[1:] if a in globals() and a.startswith("fig_")] or \
           [("fig_" + a) for a in sys.argv[1:] if ("fig_" + a) in globals()]
    if only:
        for name in only:
            globals()[name]()
        return
    fig_curves()
    fig_mech()
    fig_funnel()
    fig_bdp()
    fig_operating()
    fig_pareto_grid()
    fig_front_count()
    fig_gain_heatmap()
    fig_thr_eff()
    fig_itag_timeline()
    fig_area()
    fig_topology()
    print("figs:", sorted(p.name for p in FIGS.glob("*.png")))


if __name__ == "__main__":
    main()
