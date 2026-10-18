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
            ("goodput", 1, "goodput (B/ns)", (5.45, 3.45)),
            ("latency", 2, "平均时延 (ns)", (7.6, 2.2))):  # latency fig is not on a slide any more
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
                    # sampled peak labelled as % of the capacity bound (P = 1 values are in the slide text)
                    ax.annotate(f"峰值 {g:,.0f} ({g / cap[pat]:.0%})",
                                xy=(off, g), xytext=(-8, 16) if pat == "hotspot" else ((0, -20) if op == "write" else (-8, 10)),
                                textcoords="offset points", ha="center" if (pat == "uniform" and op == "write") else "right", fontsize=8,
                                color=style[pat]["color"])
                    cl = closed_loop_rate(f"{pat}_{op}")
                    ax.plot([xcl[pat]], [cl], marker="D", ms=6, mfc="white", mec=style[pat]["color"], mew=1.6,
                            ls="none", zorder=5)
                    ax.annotate(f"{cl:,.0f}", xy=(xcl[pat], cl), xytext=(0, 7), textcoords="offset points",
                                ha="center", fontsize=8, color=style[pat]["color"])
            if kind == "goodput":
                for pat in ("uniform", "hotspot"):
                    ax.hlines(cap[pat], 150, 1.05e5, color=style[pat]["color"], lw=1, ls=":", alpha=0.85)
                ax.text(160, MUX_CAP * 1.02, f"均匀上限 {MUX_CAP:,.0f}", color=NAVY, fontsize=8, va="bottom")
                ax.text(1.0e5, HOT_CAP * 1.04, f"hotspot 上限 {HOT_CAP:,.0f}", color=RED, fontsize=8, va="bottom", ha="right")
                ax.plot([150, 1e4], [150, 1e4], color=LIGHT, lw=1, zorder=0, label="goodput = 注入率")
                ax.set_ylim(0, 8700)
                ax.axvline(1.25e5, color=GRAY, lw=0.8, ls="-", alpha=0.5)
                ax.text(2.2e5, 8300, "闭环 off", ha="center", fontsize=8, color=GRAY)
                ax.set_xlim(150, 4.5e5)
            else:
                ax.set_ylim(0, 8000)
                ax.set_xlim(150, 1.4e5)
            ax.set_xscale("log")
            ax.set_xlabel("注入率 offered (B/ns，对数；P=1 为 92,160)", fontsize=8.5)
            ax.set_title(("读" if op == "read" else "写") + (" goodput" if kind == "goodput" else " 平均时延"),
                         fontsize=11)
            ax.grid(alpha=0.25)
            ax.tick_params(labelsize=8.5)
        axes[0].set_ylabel(ylab, fontsize=9.5)
        if kind == "goodput":
            h, l = axes[0].get_legend_handles_labels()
            from matplotlib.lines import Line2D
            h += [Line2D([], [], marker="*", ms=11, color="w", mfc=GRAY, mec="black", mew=0.6),
                  Line2D([], [], marker="D", ms=6, color="w", mfc="white", mec=GRAY, mew=1.6)]
            l += ["开环采样峰值", "闭环 off：总字节 ÷ makespan"]
            fig.legend(h, l, loc="lower center", ncol=3, frameon=False, fontsize=8.5,
                       bbox_to_anchor=(0.5, -0.01), columnspacing=1.0, handlelength=1.6)
            fig.tight_layout(rect=(0, 0.15, 1, 1))
        else:
            fig.tight_layout()
        save(fig, f"curve_{kind}.png")
    return curves


def fig_mech():
    """Time series of the uniform-read collapse (from mech_v3.json, built by make_mech_v3.py)."""
    m = json.loads((HERE / "mech_v3.json").read_text())["runs"]
    sel = [("ur_p16", "P=1/16（注入 5,767）", TEAL), ("ur_p8", "P=1/8（注入 11,528）", AMBER),
           ("ur_p1", "P=1（注入 92,160）", RED)]
    fig, (a1, a2) = plt.subplots(2, 1, figsize=(4.55, 3.3), sharex=True)
    for key, lab, c in sel:
        ts = m[key]["series"]
        t = [x["t_ns"] / 1000 for x in ts]
        a1.plot(t, [x["goodput"] for x in ts], color=c, lw=1.5, label=lab)
        a2.plot(t, [x["live_mean"] for x in ts], color=c, lw=1.5)
    a1.axhline(MUX_CAP, color=NAVY, lw=1, ls=":")
    a1.text(39.8, MUX_CAP * 1.015, f"上限 {MUX_CAP:,.0f}", color=NAVY, fontsize=8.5, ha="right", va="bottom")
    a1.set_ylim(0, 9000)
    a1.set_ylabel("goodput (B/ns)\n每 1 µs 窗口", fontsize=8.5)
    h, l = a1.get_legend_handles_labels()
    fig.legend(h, ["P=1/16（注入 5,767）", "P=1/8（注入 11,528）", "P=1（注入 92,160）"], loc="upper center", ncol=1, frameon=False, fontsize=8.5,
               bbox_to_anchor=(0.62, 0.97), handlelength=1.4)
    a2.axhline(120 * 512, color=NAVY, lw=1, ls=":")
    a2.text(39.8, 120 * 512 * 1.02, "120 × 512 = 61,440（outstanding 上限）", color=NAVY, fontsize=8.5,
            ha="right", va="bottom")
    a2.set_ylim(0, 72000)
    a2.set_ylabel("在途事务数\n（已发出未完成）", fontsize=8.5)
    a2.set_xlabel("时间 (µs)", fontsize=8.5)
    for ax in (a1, a2):
        ax.grid(alpha=0.25)
        ax.tick_params(labelsize=8.5)
    fig.tight_layout(rect=(0, 0, 1, 1))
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
    fig, ax = plt.subplots(figsize=(3.7, 3.4))
    x = range(len(cases))
    ax.bar([i - 0.2 for i in x], [c[1] for c in cases], width=0.38, color=TEAL, label="峰值点所需在途事务 / core")
    ax.bar([i + 0.2 for i in x], [512, 512], width=0.38, color=GRAY, label="硬件允许（读 outstanding 512）")
    for i, (name, v) in enumerate(cases):
        ax.text(i - 0.2, v * 1.15, f"{v:.1f}", ha="center", fontsize=10, color=TEAL, fontweight="bold")
        ax.text(i + 0.2, 512 * 1.15, "512", ha="center", fontsize=10, color=GRAY)
        ax.annotate("", xy=(i - 0.2, v * 1.9), xytext=(i - 0.2, 480),
                    arrowprops=dict(arrowstyle="<->", color=RED, lw=1.2))
        ax.text(i - 0.17, (v * 480) ** 0.5, f" {512 / v:.0f}×", ha="left", va="center", fontsize=10.5,
                color=RED, fontweight="bold")
    ax.set_yscale("log")
    ax.set_ylim(1, 3000)
    ax.set_xticks(list(x))
    ax.set_xticklabels([c[0] for c in cases])
    ax.set_ylabel("每 core 在途事务数（对数）", fontsize=8.5)
    ax.tick_params(labelsize=8.5)
    ax.legend(frameon=False, loc="upper center", bbox_to_anchor=(0.5, -0.1), ncol=1, fontsize=8.5)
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
    fig, ax = plt.subplots(figsize=(5.0, 2.95))
    ax.set_xlim(0, 20)
    ax.set_ylim(0, 10.2)
    ax.axis("off")
    ax.text(10, 9.75, "Top die ×12：2 条 H 环 · 21 CS · 2.5 GHz",
            ha="center", fontsize=8.5, color=TEAL, fontweight="bold")
    for g, (x0, bot, tops) in enumerate(((0.3, 0, range(1, 7)), (10.4, 7, range(8, 14)))):
        ax.add_patch(FancyBboxPatch((x0, 0.3), 9.3, 3.4, boxstyle="round,pad=0.05",
                                    fc="#E8EEF5", ec=NAVY, lw=1.5))
        ax.text(x0 + 4.65, 3.05, f"Bottom die {bot}", ha="center", fontsize=9.5, fontweight="bold", color=NAVY)
        ax.text(x0 + 4.65, 2.2, "28 环（12 H + 16 V），1.8 GHz", ha="center", fontsize=8.5)
        ax.text(x0 + 4.65, 1.4, "96 HA · 48 条 3DIO 链路", ha="center", fontsize=8.5)
        ax.text(x0 + 4.65, 0.7, "链路 = H 口 + V 口，共用 Mux", ha="center", fontsize=8, color=GRAY)
        for k, t in enumerate(tops):
            x = x0 + 0.1 + k * 1.52
            ax.add_patch(FancyBboxPatch((x, 7.1), 1.3, 2.0, boxstyle="round,pad=0.04",
                                        fc="white", ec=TEAL, lw=1.3))
            ax.text(x + 0.65, 8.1, f"T{t}", ha="center", va="center", fontsize=8.5, fontweight="bold", color=TEAL)
            for j in range(8):
                xx = x + 0.14 + j * 0.145
                ax.plot([xx, xx], [3.75, 7.05], color=AMBER, lw=1.0, alpha=0.9)
        ax.text(x0 + 4.65, 6.0, "每颗 top 8 条 3DIO 链路", ha="center", va="center", fontsize=8.5,
                color="#9A6A1F", bbox=dict(fc="white", ec="none", pad=1.5))
    ax.text(10, 4.7, "共 96 条链路\n每条每方向 80 B/ns", ha="center", va="center", fontsize=8.5,
            color=NAVY, fontweight="bold", bbox=dict(fc="white", ec=NAVY, lw=0.8, pad=2))
    save(fig, "topology.png")


# (v4b) the collective heat map, selection scatter and la16 figures were removed with the scope change; the selection chart is drawn natively in build_deck.js.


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
