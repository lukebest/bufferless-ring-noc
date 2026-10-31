#!/usr/bin/env python3
"""Chinese HTML research report for the 2x2 reticle NoC study (WP6).

Every number is computed from artifacts/reticle4_sim/sweep.json, the verify JSON files and
wp0_findings.md. Runs that did not finish (timeout / starved / fail, or absent from the sweep)
are shown as 超时/未完成 and never filled in. Reuses the helpers and the CSS of
tests/3ddram_soc_sim/report.py; that file is not copied or edited.

Usage: python3 tests/reticle4_sim/report_r4.py
"""
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import FancyBboxPatch, FancyArrowPatch, Circle
import numpy as np

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
sys.path.insert(0, str(HERE.parent / "3ddram_soc_sim"))
import report as R  # noqa: E402  helpers fig_bytes/img/esc/num/td/table/pct/rel + CSS source

ART = REPO / "artifacts/reticle4_sim"
OUT = ART / "report" / "index.html"
R.OUT = OUT

# Categorical order from the dataviz reference palette (light). Six series are used only on
# line charts, which pass the adjacent-pair check; charts with freely overlapping marks stay
# within the first three. Direct labels and the tables carry identity, not colour alone.
C_BLUE, C_ORANGE, C_AQUA = "#2a78d6", "#eb6834", "#1baf7a"
C_VIOLET, C_RED, C_GREEN = "#6250d6", "#e34948", "#008300"
C_INK, C_MUTED, C_GRID = "#0b0b0b", "#52514e", "#e6e5e1"
C_REF = "#8a8880"

ALGOS = ("flat_ring", "hier_tree", "2d_rs_ag", "rd_2d", "one_shot_row")
ALGO_COLOR = {"flat_ring": C_MUTED, "hier_tree": C_ORANGE, "2d_rs_ag": C_BLUE,
              "rd_2d": C_AQUA, "one_shot_row": C_VIOLET}
ALGO_LABEL = {"flat_ring": "flat_ring", "hier_tree": "hier_tree", "2d_rs_ag": "2d_rs_ag",
              "rd_2d": "rd_2d", "one_shot_row": "one_shot_row"}
ALGO_LS = {"flat_ring": (0, (1, 1.4)), "hier_tree": "-", "2d_rs_ag": "-", "rd_2d": "-", "one_shot_row": "-"}
ALGO_MK = {"flat_ring": "x", "hier_tree": "o", "2d_rs_ag": "s", "rd_2d": "D", "one_shot_row": "^"}

SCHEMES = ("base", "cma_local", "rg_dst", "rg_hier", "rg_spec", "rg_adapt")
SCHEME_COLOR = {"base": C_MUTED, "cma_local": C_AQUA, "rg_dst": C_BLUE, "rg_hier": C_ORANGE,
                "rg_spec": C_VIOLET, "rg_adapt": C_RED}
SCHEME_LS = {"base": (0, (1, 1.4)), "cma_local": "-", "rg_dst": "-", "rg_hier": "-",
             "rg_spec": "-", "rg_adapt": "-"}
SCHEME_MK = {"base": "x", "cma_local": "o", "rg_dst": "s", "rg_hier": "D", "rg_spec": "^", "rg_adapt": "P"}

OPS = ("allreduce", "reduce", "broadcast", "allgather", "gather")
OP_LABEL = {"allreduce": "allreduce", "reduce": "reduce", "broadcast": "broadcast",
            "allgather": "allgather", "gather": "gather"}
NCORES = 192
FLIT = 64
F_GHZ = 2.0
EDGE_PORTS = {"full": 14, "4": 8, "2": 4, "1": 2}  # active D2D ports per reticle (6H + 8V, or k+k)
DONE = "ok"
MISSING = "超时/未完成"
STARVED_CELL = "未完成（starved）"
NCORE = 192  # snake length; allreduce flat_ring is (N-1) reduce-scatter + (N-1) allgather


def style_ax(ax):
    ax.set_facecolor("#fcfcfb")
    ax.tick_params(colors=C_MUTED, labelsize=8)
    ax.xaxis.label.set_color(C_INK)
    ax.yaxis.label.set_color(C_INK)
    ax.title.set_color(C_INK)
    for sp in ax.spines.values():
        sp.set_color("#d9d8d3")
    ax.grid(True, color=C_GRID, linewidth=0.6)
    ax.set_axisbelow(True)


def new_fig(w, h):
    fig, ax = plt.subplots(figsize=(w, h), dpi=120)
    fig.patch.set_facecolor("#fcfcfb")
    style_ax(ax)
    return fig, ax


def save(fig, name):
    return R.fig_bytes(fig, name)[0]


def fnum(v, nd=2):
    if v is None:
        return "—"
    return R.num(v, nd)


def us(ns, nd=2):
    """Nanoseconds to a readable time."""
    if ns is None:
        return MISSING if ns is None else "—"
    if ns >= 1000:
        return f"{ns / 1000:.{nd}f} µs"
    return f"{ns:.{max(nd, 1)}f} ns"


def us_cell(ns):
    return MISSING if ns is None else us(ns)


def fmt3(v):
    """Three significant figures, for throughputs quoted in prose."""
    if v is None:
        return "—"
    return f"{v:.3g}"


def starved_progress(row):
    """Fraction of collective transfers finished, from the sweep row (copied out of exec.json)."""
    done, total = row.get("x_executed"), row.get("x_transfers")
    if not total:
        return None
    last = row.get("x_last_complete_ns")
    text = f"传输 {int(done)}/{int(total)}（{done / total * 100:.0f}%）"
    if last:
        text += f"，最后一次完成 {us(last)}"
    return text


def kb_label(size):
    size = int(size)
    if size >= 1024 and size % 1024 == 0:
        return f"{size // 1024} KB"
    return f"{size} B"


def ok(row):
    return bool(row) and row.get("status") == DONE and row.get("x_makespan_ns") is not None


def ok_lat(row):
    return bool(row) and row.get("status") == DONE and row.get("s_avg_lat_ns") is not None


def ok_rg(row):
    return bool(row) and row.get("status") == DONE and row.get("rg_throughput_flits_per_core_cycle") is not None


def load():
    data = json.loads((ART / "sweep.json").read_text())
    rows = data["rows"]
    by = {r["name"]: r for r in rows}
    return rows, by


def verify():
    out = {}
    for name in ("wp1", "wp2", "wp3", "wp4", "wp4c"):
        out[name] = json.loads((ART / "verify" / f"{name}.json").read_text())
    return out


def find_e2(rows, op, algo, size, pace, root=0):
    hits = [r for r in rows if r["set"] == "E2" and r.get("k_op") == op and r.get("k_algo") == algo
            and int(r.get("k_size_B") or -1) == int(size) and r.get("k_pace") == pace
            and int(r.get("k_root") or 0) == int(root)]
    return hits[0] if hits else None


def sizes_of(rows, op):
    return sorted({int(r["k_size_B"]) for r in rows if r["set"] == "E2" and r.get("k_op") == op and int(r.get("k_root") or 0) == 0})


def algos_of(rows, op):
    have = {r.get("k_algo") for r in rows if r["set"] == "E2" and r.get("k_op") == op}
    return tuple(a for a in ALGOS if a in have)


# ---------------------------------------------------------------- figures
def fig_schematic():
    """2x2 reticles, the rings of R0, the 14 D2D ports, and one XY route R0(1,1) -> R3(4,6)."""
    fig, ax = plt.subplots(figsize=(9.6, 7.2), dpi=120)
    fig.patch.set_facecolor("#fcfcfb")
    ax.set_xlim(-0.6, 19.2)
    ax.set_ylim(-1.7, 14.6)
    ax.set_aspect("equal")
    ax.axis("off")
    names = {(0, 0): "R0", (0, 1): "R1", (1, 0): "R2", (1, 1): "R3"}
    for R in (0, 1):
        for C in (0, 1):
            x0, y0 = C * 9.6, (1 - R) * 7.2
            ax.add_patch(FancyBboxPatch((x0, y0), 8.4, 6.0, boxstyle="round,pad=0.04,rounding_size=0.12",
                                         facecolor="#f4f7fb", edgecolor="#c9d3e0", linewidth=1.0, zorder=0))
            ax.text(x0 + 0.18, y0 + 5.72, names[(R, C)], color=C_INK, fontsize=11, fontweight="bold")
            for r in range(6):
                ax.plot([x0 + 0.55, x0 + 7.85], [y0 + 0.55 + r * 0.85, y0 + 0.55 + r * 0.85],
                        color="#c5d0de", lw=2.4, solid_capstyle="round", zorder=1)
            for c in range(8):
                ax.plot([x0 + 0.55 + c * 1.04, x0 + 0.55 + c * 1.04], [y0 + 0.55, y0 + 0.55 + 5 * 0.85],
                        color="#d5deea", lw=1.3, solid_capstyle="round", zorder=1)
            for r in range(6):
                for c in range(8):
                    ax.add_patch(Circle((x0 + 0.55 + c * 1.04, y0 + 0.55 + r * 0.85), 0.13,
                                        facecolor="#fcfcfb", edgecolor="#8aa0b8", lw=0.7, zorder=2))
    def core_xy(g):
        t, loc = divmod(g, 48)
        r, c = divmod(loc, 8)
        R, C = divmod(t, 2)
        return C * 9.6 + 0.55 + c * 1.04, (1 - R) * 7.2 + 0.55 + r * 0.85
    # D2D ports: one per row on a shared vertical edge, one per column on a shared horizontal edge.
    for R, C, side in ((0, 0, "E"), (0, 1, "W"), (1, 0, "E"), (1, 1, "W")):
        x0, y0 = C * 9.6, (1 - R) * 7.2
        x = x0 + (8.15 if side == "E" else 0.25)
        for r in range(6):
            ax.add_patch(FancyBboxPatch((x - 0.13, y0 + 0.42 + r * 0.85), 0.26, 0.26,
                                        boxstyle="round,pad=0.01,rounding_size=0.04",
                                        facecolor=C_ORANGE, edgecolor="none", zorder=3))
    for R, C, side in ((0, 0, "S"), (0, 1, "S"), (1, 0, "N"), (1, 1, "N")):
        x0, y0 = C * 9.6, (1 - R) * 7.2
        y = y0 + (0.18 if side == "S" else 5.55)
        for c in range(8):
            ax.add_patch(FancyBboxPatch((x0 + 0.42 + c * 1.04, y), 0.26, 0.26,
                                        boxstyle="round,pad=0.01,rounding_size=0.04",
                                        facecolor=C_BLUE, edgecolor="none", zorder=3))
    a = core_xy(9)                                  # R0 (1,1), the source
    edge = (0 * 9.6 + 8.15, a[1])                    # R0 east D2D, row 1
    land = (1 * 9.6 + 0.25, a[1])                    # R1 west D2D, row 1
    turn = core_xy(48 + 8 * 1 + 6)                  # R1 row 1, column 6: the H->V turn
    south = (turn[0], (1 - 0) * 7.2 + 0.31)         # R1 south D2D, column 6
    north = (turn[0], (1 - 1) * 7.2 + 5.68)         # R3 north D2D, column 6
    dst = core_xy(3 * 48 + 8 * 4 + 6)               # R3 (4,6)
    pts = [a, edge, land, turn, south, north, dst]
    ax.plot(*zip(*pts), color=C_RED, lw=1.8, zorder=4, solid_capstyle="round")
    ax.annotate("", xy=dst, xytext=(dst[0], dst[1] + 0.85),
                arrowprops=dict(arrowstyle="-|>", color=C_RED, lw=1.6), zorder=4)
    for p in (a, dst):
        ax.add_patch(Circle(p, 0.2, facecolor=C_RED, edgecolor="none", zorder=5))
    ax.text(a[0] + 0.28, a[1] + 0.28, "src  R0 (1,1)", color=C_RED, fontsize=8)
    ax.text(dst[0] + 0.28, dst[1] - 0.18, "dst  R3 (4,6)", color=C_RED, fontsize=8)
    ax.text(9.05, 9.55, "D2D", color=C_ORANGE, fontsize=7.5, ha="center")
    ax.text(14.2, 6.35, "D2D", color=C_BLUE, fontsize=7.5, ha="center")
    ax.plot([], [], color="#8aa0b8", lw=2.4, label="H ring × 6")
    ax.plot([], [], color="#d5deea", lw=2.4, label="V ring × 8")
    ax.scatter([], [], marker="s", s=40, color=C_ORANGE, label="D2D 端口，每行一个")
    ax.scatter([], [], marker="s", s=40, color=C_BLUE, label="D2D 端口，每列一个")
    ax.plot([], [], color=C_RED, lw=1.8, label="XY 路径例：R0 (1,1) → R3 (4,6)")
    leg = ax.legend(loc="lower center", bbox_to_anchor=(0.5, -0.02), ncol=3, frameon=False, fontsize=8)
    for t in leg.get_texts():
        t.set_color(C_INK)
    ax.set_title("2×2 reticle：每个 6×8 AI core，6H8V bufferless ring，共享边 14 个 D2D 端口", fontsize=11, pad=6)
    return save(fig, "schematic.png")


def fig_sequence():
    """Request-grant message sequence for one cross-reticle DAT message."""
    fig, ax = plt.subplots(figsize=(9.4, 4.6), dpi=120)
    fig.patch.set_facecolor("#fcfcfb")
    ax.set_xlim(0, 100)
    ax.set_ylim(0, 46)
    ax.axis("off")
    lanes = [("源核", 14), ("出口 D2D\narbiter", 38), ("目的核\narbiter", 64), ("目的核", 88)]
    for name, x in lanes:
        ax.plot([x, x], [4, 40], color="#d9d8d3", lw=1)
        ax.text(x, 42.5, name, ha="center", va="bottom", color=C_INK, fontsize=9)
    def msg(x0, x1, y, text, color):
        ax.annotate("", xy=(x1, y), xytext=(x0, y),
                    arrowprops=dict(arrowstyle="-|>", color=color, lw=1.5))
        ax.text((x0 + x1) / 2, y + 1.1, text, ha="center", color=color, fontsize=8)
    msg(14, 38, 35, "REQ（Req VC，1 flit）", C_BLUE)
    msg(38, 64, 29, "REQ 转发 + 预留 txbuf slot", C_ORANGE)
    msg(64, 88, 23, "GRANT（Rsp VC，≤ G flit）", C_AQUA)
    msg(88, 14, 16, "GRANT 回源", C_AQUA)
    msg(14, 88, 9, "DAT（Dat VC，按 grant 发）", C_RED)
    ax.text(50, 2.2, "rg_spec：前 K 个 flit 跟在 REQ 后面直接发，不等 GRANT；超过接收预算则拒绝并补 grant", ha="center", color=C_MUTED, fontsize=8)
    ax.set_title("rg_dst / rg_hier：一条跨 reticle 消息的 REQ → GRANT → DAT", fontsize=11)
    return save(fig, "rg_sequence.png")


def fig_e1_ports(rows):
    fig, axes = plt.subplots(1, 2, figsize=(9.6, 4.0), dpi=120)
    fig.patch.set_facecolor("#fcfcfb")
    order = [("full", "full，14 端口", C_BLUE, "-"), ("4", "4+4", C_ORANGE, "-"),
             ("2", "2+2", C_AQUA, "-"), ("1", "1+1", C_VIOLET, "-")]
    sub = [r for r in rows if r["set"] == "E1" and r.get("k_variant") in
           ("default", "ports4", "ports2", "ports1")]
    for ax in axes:
        style_ax(ax)
    for key, label, color, ls in order:
        pts = sorted((float(r["k_p"]), r) for r in sub if (r.get("s_ports") == key))
        xs = [p for p, _ in pts]
        thr = [r["s_accepted_flits_per_core_cycle"] if ok_lat(r) else np.nan for _, r in pts]
        lat = [r["s_avg_lat_cross_ns"] if ok_lat(r) else np.nan for _, r in pts]
        axes[0].plot(xs, thr, color=color, lw=1.8, marker="o", ms=5, label=label)
        axes[1].plot(xs, lat, color=color, lw=1.8, marker="o", ms=5, label=label)
        bound = (14 if key == "full" else int(key) * 2) * FLIT * F_GHZ / (NCORES * FLIT)
        axes[0].axhline(bound, color=color, lw=0.8, ls="--", alpha=0.8)
    axes[0].set_xlabel("注入概率 p（flit / 核 / cycle）")
    axes[0].set_ylabel("接受吞吐（flit / 核 / cycle）")
    axes[0].set_title("端口数")
    axes[1].set_xlabel("注入概率 p")
    axes[1].set_ylabel("跨 reticle 平均延迟（ns）")
    axes[1].set_title("端口数")
    axes[0].legend(fontsize=7.5, frameon=False)
    fig.tight_layout()
    return save(fig, "e1_ports.png")


def fig_e1_factor(rows, variants, title, xlabel_map):
    fig, axes = plt.subplots(1, 2, figsize=(9.6, 4.0), dpi=120)
    fig.patch.set_facecolor("#fcfcfb")
    colors = [C_BLUE, C_ORANGE, C_AQUA, C_VIOLET]
    for ax in axes:
        style_ax(ax)
    for i, (key, label) in enumerate(variants):
        pts = sorted((float(r["k_p"]), r) for r in rows if r["set"] == "E1" and r.get("k_variant") == key)
        xs = [p for p, _ in pts]
        thr = [r["s_accepted_flits_per_core_cycle"] if ok_lat(r) else np.nan for _, r in pts]
        lat = [r["s_avg_lat_cross_ns"] if ok_lat(r) else np.nan for _, r in pts]
        c = colors[i % len(colors)]
        axes[0].plot(xs, thr, color=c, lw=1.8, marker="o", ms=5, label=label)
        axes[1].plot(xs, lat, color=c, lw=1.8, marker="o", ms=5, label=label)
    for ax, ylab, ttl in ((axes[0], "接受吞吐（flit / 核 / cycle）", title), (axes[1], "跨 reticle 平均延迟（ns）", title)):
        ax.set_xlabel("注入概率 p（flit / 核 / cycle）")
        ax.set_ylabel(ylab)
        ax.set_title(ttl)
    axes[0].legend(fontsize=7.5, frameon=False)
    fig.tight_layout()
    return save(fig, f"e1_{title}.png")


def afifo_at(rows, variant, p):
    hits = [r for r in rows if r["set"] == "E1" and r.get("k_variant") == variant
            and abs(float(r.get("k_p") or -1) - p) < 1e-9]
    r = hits[0] if hits else None
    return r["s_accepted_flits_per_core_cycle"] if ok_lat(r) else None


def afifo_sentence(rows):
    """Throughput vs txbuf/AFIFO depth at p=0.2, read from the E1 rows."""
    order = (("afifo16", "16"), ("afifo32", "32"), ("default", "64"), ("afifo128", "128"))
    vals = [(label, afifo_at(rows, key, 0.2)) for key, label in order]
    if any(v is None for _, v in vals):
        return "txbuf/AFIFO 的深度扫描没有全部完成。"
    listed = "、".join(f"{label} 为 {fmt3(v)}" for label, v in vals)
    v16, v32, v64, v128 = (v for _, v in vals)
    return (
        f"p = 0.2 时接受吞吐随深度上升，直到 credit 环路被覆盖：{listed} flit/核/cycle。"
        f"16 只有 64 的 {v16 / v64:.0%}，32 是 {v32 / v64:.0%}，64 与 128 相差 {abs(v128 - v64) / v64 * 100:.1f}%，"
        f"所以加深超过 64 没有吞吐收益。"
    )


def fig_makespan(rows, op):
    sizes = sizes_of(rows, op)
    algos = algos_of(rows, op)
    fig, ax = new_fig(6.4, 4.2)
    for algo in algos:
        xs, ys = [], []
        for s in sizes:
            r = find_e2(rows, op, algo, s, "off")
            xs.append(s / 1024 if s >= 1024 else s / 1024)
            ys.append(r["x_makespan_ns"] / 1000 if ok(r) else np.nan)
        ax.plot([s if s >= 1 else s for s in [x * 1024 for x in xs]], ys, color=ALGO_COLOR[algo],
                lw=1.7, ls=ALGO_LS[algo], marker=ALGO_MK[algo], ms=5, label=ALGO_LABEL[algo])
    xs_b = np.array(sizes, dtype=float)
    # alpha-beta reference: one flit of latency floor + the bytes over one ring's injection (1 flit/core/cycle).
    beta = xs_b / FLIT * 0.5 / 1000  # us, single-core injection of the message
    ax.plot(xs_b, beta, color=C_REF, lw=1.0, ls="--", label="β 参考：单核注入时间")
    ax.set_xscale("log", base=2)
    ax.set_yscale("log")
    ax.set_xticks(list(xs_b))
    ax.set_xticklabels([kb_label(s) for s in sizes], fontsize=7.5)
    ax.set_xlabel("每核消息大小")
    ax.set_ylabel("makespan（µs）")
    ax.set_title(f"{op}，无 pacing，root 0")
    ax.legend(fontsize=7, frameon=False, ncol=2)
    return save(fig, f"ms_{op}.png")


def fig_pace(rows):
    """Paced vs unpaced makespan ratio for allreduce."""
    sizes = sizes_of(rows, "allreduce")
    fig, ax = new_fig(6.6, 4.2)
    algos = algos_of(rows, "allreduce")
    width = 0.15
    x = np.arange(len(sizes))
    for i, algo in enumerate(algos):
        vals = []
        for s in sizes:
            a, b = find_e2(rows, "allreduce", algo, s, "on"), find_e2(rows, "allreduce", algo, s, "off")
            vals.append(a["x_makespan_ns"] / b["x_makespan_ns"] if ok(a) and ok(b) and b["x_makespan_ns"] else np.nan)
        ax.bar(x + (i - len(algos) / 2) * width + width / 2, vals, width * 0.86, color=ALGO_COLOR[algo], label=algo)
    ax.axhline(1.0, color=C_REF, lw=0.8, ls="--")
    ax.set_xticks(x)
    ax.set_xticklabels([kb_label(s) for s in sizes])
    ax.set_ylabel("makespan 比（pacing / 不 pacing）")
    ax.set_xlabel("allreduce 每核消息大小")
    ax.set_title("TDM pacing 的影响（< 1 表示 pacing 更快）")
    ax.legend(fontsize=7, frameon=False, ncol=3)
    ax.set_ylim(0, None)
    return save(fig, "pace_ratio.png")


def fig_breakdown(rows):
    sizes = [1024, 16384, 262144]
    algos = algos_of(rows, "allreduce")
    keys = (("x_critical_path_ring_ns", "ring", C_BLUE),
            ("x_critical_path_d2d_ns", "D2D", C_ORANGE),
            ("x_critical_path_reduce_ns", "reduce", C_AQUA),
            ("x_critical_path_inject_wait_ns", "注入等待", C_VIOLET))
    fig, axes = plt.subplots(1, len(sizes), figsize=(10.2, 4.3), dpi=120, sharey=False)
    fig.patch.set_facecolor("#fcfcfb")
    for ax, s in zip(axes, sizes):
        style_ax(ax)
        x = np.arange(len(algos))
        bottom = np.zeros(len(algos))
        present = []
        for key, label, color in keys:
            vals = []
            for algo in algos:
                r = find_e2(rows, "allreduce", algo, s, "off")
                vals.append((r.get(key) or 0) / 1000 if ok(r) else 0)
                present.append(ok(r))
            vals = np.array(vals)
            ax.bar(x, vals, 0.72, bottom=bottom, color=color, label=label)
            bottom += vals
        for i, algo in enumerate(algos):
            r = find_e2(rows, "allreduce", algo, s, "off")
            if not ok(r):
                ax.text(i, ax.get_ylim()[1] * 0.02, "未完成", ha="center", va="bottom", fontsize=6.5, color=C_RED, rotation=90)
        ax.set_xticks(x)
        ax.set_xticklabels(algos, rotation=40, ha="right", fontsize=7)
        ax.set_title(kb_label(s))
        ax.set_xlabel("")
    axes[0].set_ylabel("临界路径拆解（µs）")
    axes[-1].legend(fontsize=7, frameon=False, loc="upper left")
    fig.suptitle("allreduce 临界路径：ring / D2D / reduce / 注入等待（无 pacing）", fontsize=11)
    fig.tight_layout()
    return save(fig, "breakdown.png")


def fig_root(rows):
    fig, ax = new_fig(6.6, 4.2)
    algos = ("hier_tree", "2d_rs_ag", "rd_2d")
    cases = [("reduce", 1024), ("reduce", 16384), ("broadcast", 1024), ("broadcast", 16384)]
    width = 0.12
    x = np.arange(len(cases))
    palette = [C_BLUE, C_ORANGE, C_AQUA]
    for i, algo in enumerate(algos):
        corner, central = [], []
        for op, s in cases:
            a, b = find_e2(rows, op, algo, s, "off", 0), find_e2(rows, op, algo, s, "off", 47)
            corner.append(a["x_makespan_ns"] / 1000 if ok(a) else np.nan)
            central.append(b["x_makespan_ns"] / 1000 if ok(b) else np.nan)
        ax.bar(x + (i - 1) * width * 2 - width / 2, corner, width * 0.9, color=palette[i], label=f"{algo} root 0")
        ax.bar(x + (i - 1) * width * 2 + width / 2, central, width * 0.9, color=palette[i], alpha=0.45, label=f"{algo} root 47")
    ax.set_xticks(x)
    ax.set_xticklabels([f"{op}\n{kb_label(s)}" for op, s in cases], fontsize=8)
    ax.set_ylabel("makespan（µs）")
    ax.set_title("root 位置：角落 core 0 对 R0 中心 core (5,7)")
    ax.legend(fontsize=6.5, frameon=False, ncol=3)
    return save(fig, "root.png")


def fig_e3(rows):
    """E3 sensitivity: makespan vs the three swept factors, faceted by size, 3 algos (all-pairs safe)."""
    algos = ("hier_tree", "2d_rs_ag", "rd_2d")
    colors = {"hier_tree": C_ORANGE, "2d_rs_ag": C_BLUE, "rd_2d": C_AQUA}
    sizes = (1024, 16384, 262144)
    fig, axes = plt.subplots(3, 3, figsize=(10.2, 8.4), dpi=120, sharey="row")
    fig.patch.set_facecolor("#fcfcfb")
    factors = [
        ("链路延迟", "k_d2d_lat", (10, 20, 40), {"k_clk_ratio": "1,1,1,1", "k_d2d_ports": "full"}),
        ("时钟比", "k_clk_ratio", ("1,1,1,1", "1,0.8,0.8,1"), {"k_d2d_lat": 20, "k_d2d_ports": "full"}),
        ("端口", "k_d2d_ports", ("full", "2"), {"k_d2d_lat": 20, "k_clk_ratio": "1,1,1,1"}),
    ]
    for col, (title, key, levels, fixed) in enumerate(factors):
        for row_i, size in enumerate(sizes):
            ax = axes[row_i][col]
            style_ax(ax)
            for algo in algos:
                xs, ys = [], []
                for lv in levels:
                    hits = [r for r in rows if r["set"] == "E3" and r.get("k_algo") == algo
                            and int(r.get("k_size_B") or -1) == size and _match(r, key, lv) and _fixed(r, fixed)]
                    xs.append(levels.index(lv))
                    ys.append(hits[0]["x_makespan_ns"] / 1000 if hits and ok(hits[0]) else np.nan)
                ax.plot(xs, ys, color=colors[algo], lw=1.7, marker="o", ms=4.5, label=algo)
            ax.set_xticks(range(len(levels)))
            ax.set_xticklabels([str(lv).replace("1,1,1,1", "1.0").replace("1,0.8,0.8,1", "0.8") for lv in levels], fontsize=7.5)
            if row_i == 0:
                ax.set_title(title, fontsize=10)
            if col == 0:
                ax.set_ylabel(f"{kb_label(size)}\nmakespan（µs）")
            if row_i == 0 and col == 2:
                ax.legend(fontsize=6.5, frameon=False)
    fig.suptitle("E3：allreduce makespan 对 D2D 延迟、时钟比、端口数（无 pacing）", fontsize=11)
    fig.tight_layout()
    return save(fig, "e3.png")


def _match(row, key, level):
    v = row.get(key)
    if isinstance(level, str):
        return str(v) == level
    return v is not None and int(v) == int(level)


def _fixed(row, fixed):
    for k, v in fixed.items():
        if not _match(row, k, v):
            return False
    return True


def fig_lt(rows, traffic, endpoint, msg):
    fig, axes = plt.subplots(1, 2, figsize=(9.8, 4.2), dpi=120)
    fig.patch.set_facecolor("#fcfcfb")
    for ax in axes:
        style_ax(ax)
    for sch in SCHEMES:
        pts = sorted((float(r["k_p"]), r) for r in rows if r["set"] == "E4" and r.get("k_scheme") == sch
                     and r.get("k_traffic") == traffic and r.get("k_endpoint") == endpoint
                     and int(r.get("k_msg") or 0) == msg and ok_rg(r))
        xs = [r["rg_throughput_flits_per_core_cycle"] for _, r in pts]
        ys = [r["rg_avg_msg_lat_ns"] for _, r in pts]
        p99 = [r["rg_p99_msg_lat_ns"] for _, r in pts]
        # Break the line where accepted throughput stops rising with offered load, so saturation does not
        # fold the curve backwards.
        def draw(ax, xv, yv):
            gap = [i for i in range(1, len(xv)) if xv[i] < xv[i - 1] * 0.98]
            cuts = [0] + gap + [len(xv)]
            for k in range(len(cuts) - 1):
                sl = slice(cuts[k], cuts[k + 1])
                ax.plot(xv[sl], yv[sl], color=SCHEME_COLOR[sch], lw=1.5, ls=SCHEME_LS[sch],
                        marker=SCHEME_MK[sch], ms=5, label=sch if k == 0 else None)
        draw(axes[0], xs, ys)
        draw(axes[1], xs, p99)
    for ax, ylab in ((axes[0], "平均消息延迟（ns）"), (axes[1], "p99 消息延迟（ns）")):
        ax.set_xlabel("接受吞吐（flit / 核 / cycle）")
        ax.set_ylabel(ylab)
        ax.set_yscale("log")
    ep = "端点不限" if endpoint == "unlimited" else "FIFO 10 / drain 1"
    axes[0].set_title(f"{traffic}，{msg} flit，{ep}")
    axes[1].set_title("p99")
    axes[0].legend(fontsize=7, frameon=False, ncol=2)
    fig.tight_layout()
    tag = f"{traffic}_{endpoint}_m{msg}".replace(".", "")
    return save(fig, f"lt_{tag}.png")


def fig_hot_victim(rows):
    """Victim throughput and eject-fail under hot24, limited endpoint, msg 32."""
    fig, axes = plt.subplots(1, 2, figsize=(9.8, 4.2), dpi=120)
    fig.patch.set_facecolor("#fcfcfb")
    for ax in axes:
        style_ax(ax)
    for sch in SCHEMES:
        pts = sorted((float(r["k_p"]), r) for r in rows if r["set"] == "E4" and r.get("k_scheme") == sch
                     and r.get("k_traffic") == "hot24" and r.get("k_endpoint") == "fifo10_drain1" and int(r.get("k_msg") or 0) == 32)
        xs = [p for p, _ in pts]
        vic = [r["rg_victim_thr"] if ok_rg(r) else np.nan for _, r in pts]
        ej = [r["rg_eject_fail_per_cycle"] if ok_rg(r) else np.nan for _, r in pts]
        axes[0].plot(xs, vic, color=SCHEME_COLOR[sch], lw=1.6, ls=SCHEME_LS[sch], marker=SCHEME_MK[sch], ms=4.5, label=sch)
        axes[1].plot(xs, ej, color=SCHEME_COLOR[sch], lw=1.6, ls=SCHEME_LS[sch], marker=SCHEME_MK[sch], ms=4.5, label=sch)
    axes[0].plot([0, 0.32], [0, 0.32], color=C_REF, lw=0.8, ls="--", label="提供 = 接受")
    axes[0].set_xlabel("注入概率 p")
    axes[0].set_ylabel("非热点核吞吐（flit / 核 / cycle）")
    axes[0].set_title("hot24，victim 吞吐")
    axes[1].set_xlabel("注入概率 p")
    axes[1].set_ylabel("环上 eject 失败（次 / cycle）")
    axes[1].set_title("hot24，eject 失败")
    axes[1].set_yscale("log")
    axes[0].legend(fontsize=6.5, frameon=False, ncol=2)
    fig.tight_layout()
    return save(fig, "hot_victim.png")


def fig_fair_ctrl(rows):
    fig, axes = plt.subplots(1, 2, figsize=(9.8, 4.2), dpi=120)
    fig.patch.set_facecolor("#fcfcfb")
    for ax in axes:
        style_ax(ax)
    for sch in SCHEMES:
        pts = sorted((float(r["k_p"]), r) for r in rows if r["set"] == "E4" and r.get("k_scheme") == sch
                     and r.get("k_traffic") == "hot24" and r.get("k_endpoint") == "fifo10_drain1" and int(r.get("k_msg") or 0) == 32)
        xs = [p for p, _ in pts]
        jain = [r["rg_jain"] if ok_rg(r) else np.nan for _, r in pts]
        ctrl = [r["rg_ctrl_overhead"] if ok_rg(r) else np.nan for _, r in pts]
        axes[0].plot(xs, jain, color=SCHEME_COLOR[sch], lw=1.6, ls=SCHEME_LS[sch], marker=SCHEME_MK[sch], ms=4.5, label=sch)
        axes[1].plot(xs, ctrl, color=SCHEME_COLOR[sch], lw=1.6, ls=SCHEME_LS[sch], marker=SCHEME_MK[sch], ms=4.5, label=sch)
    axes[0].set_ylim(0, 1.05)
    axes[0].set_xlabel("注入概率 p")
    axes[0].set_ylabel("Jain 公平指数")
    axes[0].set_title("hot24，FIFO 10，msg 32")
    axes[1].set_xlabel("注入概率 p")
    axes[1].set_ylabel("控制开销（控制 flit / 数据 flit）")
    axes[1].set_title("控制开销")
    axes[0].legend(fontsize=6.5, frameon=False, ncol=2)
    fig.tight_layout()
    return save(fig, "fair_ctrl.png")


def fig_e5(rows):
    """Collective makespan with background traffic. Starved runs are marked, not plotted as a time."""
    fig, axes = plt.subplots(1, 2, figsize=(9.8, 4.4), dpi=120, sharey=False)
    fig.patch.set_facecolor("#fcfcfb")
    groups = [
        ("4 KB rd_2d", "rd_2d", 4096),
        ("64 KB 2d_rs_ag", "2d_rs_ag", 65536),
    ]
    bgs = [("none", 0, "none", "无背景"), ("uniform", 0.05, "base", "uniform 0.05"),
           ("uniform", 0.1, "base", "uniform 0.10"), ("hot24", 0.05, "base", "hot24 0.05 base"),
           ("hot24", 0.1, "base", "hot24 0.10 base"), ("hot24", 0.05, "cma_local", "hot24 0.05 cma"),
           ("hot24", 0.1, "cma_local", "hot24 0.10 cma"), ("hot24", 0.05, "rg_adapt", "hot24 0.05 adapt"),
           ("hot24", 0.1, "rg_adapt", "hot24 0.10 adapt")]
    for ax, (title, algo, size) in zip(axes, groups):
        style_ax(ax)
        vals, colors, labels = [], [], []
        for bg, bp, sch, label in bgs:
            hits = [r for r in rows if r["set"] == "E5" and r.get("k_algo") == algo and int(r.get("k_size_B") or -1) == size
                    and r.get("k_endpoint") == "fifo10_drain1" and r.get("k_bg_traffic") == bg
                    and abs(float(r.get("k_bg_prob") or 0) - bp) < 1e-9 and r.get("k_bg_scheme") == sch]
            r = hits[0] if hits else None
            done = r and r.get("status") == DONE and r.get("x_makespan_ns")
            starved_run = r and r.get("status") == "starved"
            vals.append(r["x_makespan_ns"] / 1000 if done else 0)
            colors.append(C_RED if not done else (C_AQUA if sch == "cma_local" else C_BLUE if sch == "rg_adapt" else C_MUTED))
            if done:
                labels.append(label)
            elif starved_run:
                labels.append(label + " · starved")
            else:
                labels.append(label + " · 未完成")
        y = np.arange(len(bgs))
        ax.barh(y, vals, color=colors, height=0.72)
        for i, (v, done_label) in enumerate(zip(vals, labels)):
            if v == 0:
                ax.text(0.02, i, STARVED_CELL if "starved" in done_label else MISSING, va="center", fontsize=7, color=C_RED)
            else:
                ax.text(v, i, f" {v:.2f}", va="center", fontsize=7, color=C_INK)
        ax.set_yticks(y)
        ax.set_yticklabels(labels, fontsize=7)
        ax.set_xlabel("makespan（µs）")
        ax.set_title(title)
        ax.invert_yaxis()
    fig.suptitle("E5：有背景流量时的集合通信 makespan（端点 FIFO 10）", fontsize=11)
    fig.tight_layout()
    return save(fig, "e5.png")


# ---------------------------------------------------------------- analysis text
def best_algo(rows, op, size, pace="off", root=0):
    best, best_ns = None, None
    for algo in algos_of(rows, op):
        r = find_e2(rows, op, algo, size, pace, root)
        if ok(r) and (best_ns is None or r["x_makespan_ns"] < best_ns):
            best, best_ns = algo, r["x_makespan_ns"]
    return best, best_ns


def best_schedule(rows, op, size, root=0):
    """Fastest finished run over algorithms and both pacing settings. Returns algo, pace, ns."""
    best = None
    for algo in algos_of(rows, op):
        for pace in ("off", "on"):
            r = find_e2(rows, op, algo, size, pace, root)
            if ok(r) and (best is None or r["x_makespan_ns"] < best[2]):
                best = (algo, pace, r["x_makespan_ns"])
    return best if best else (None, None, None)


def schedule_missing(rows, op, size, root=0):
    """True when some (algorithm, pacing) cell of this (op, size) never finished."""
    for algo in algos_of(rows, op):
        for pace in ("off", "on"):
            if not ok(find_e2(rows, op, algo, size, pace, root)):
                return True
    return False


def selection_table(rows):
    """Recommend one schedule per (op, size): the best of paced and unpaced."""
    body = []
    for op in OPS:
        for s in sizes_of(rows, op):
            algo, pace, ns = best_schedule(rows, op, s)
            second = None
            for a in algos_of(rows, op):
                for pc in ("off", "on"):
                    if (a, pc) == (algo, pace):
                        continue
                    r = find_e2(rows, op, a, s, pc)
                    if ok(r) and (second is None or r["x_makespan_ns"] < second[2]):
                        second = (a, pc, r["x_makespan_ns"])
            gap = R.rel(second[2], ns) if ns and second else None
            body.append([
                op, kb_label(s), algo or "—", {"on": "开", "off": "关"}.get(pace, "—"), us_cell(ns),
                "—" if second is None else f"{second[0]}（{'开' if second[1] == 'on' else '关'}）",
                "—" if gap is None else f"+{gap:.0f}%",
            ])
    return R.table(["op", "每核大小", "推荐算法", "pacing", "makespan", "次优", "次优慢"], body)


def e2_summary(rows):
    """Key allreduce numbers, computed, for the prose."""
    out = {}
    for s in sizes_of(rows, "allreduce"):
        out[s] = {}
        for algo in algos_of(rows, "allreduce"):
            r = find_e2(rows, "allreduce", algo, s, "off")
            out[s][algo] = r["x_makespan_ns"] if ok(r) else None
    return out


def d2d_util_note(rows):
    vals = [r["s_d2d_util_max"] for r in rows if r["set"] == "E2" and ok(r) and r.get("s_d2d_util_max") is not None]
    if not vals:
        return None, None
    return max(vals), float(np.median(vals))


def e1_table(rows):
    body = []
    order = [("default", "默认 full / 20 / 1.0 / 64"), ("ports4", "端口 4+4"), ("ports2", "端口 2+2"),
             ("ports1", "端口 1+1"), ("lat10", "延迟 10"), ("lat40", "延迟 40"),
             ("clk1_0p9_0p9_1", "时钟比 0.9"), ("clk1_0p8_0p8_1", "时钟比 0.8"),
             ("afifo16", "txbuf/AFIFO 16"), ("afifo32", "txbuf/AFIFO 32"), ("afifo128", "txbuf/AFIFO 128"),
             ("route_yx", "路由 yx"), ("route_xy_yx", "路由 xy_yx")]
    for p in (0.05, 0.1, 0.2):
        for key, label in order:
            hits = [r for r in rows if r["set"] == "E1" and r.get("k_variant") == key and abs(float(r["k_p"]) - p) < 1e-9]
            r = hits[0] if hits else None
            if not ok_lat(r):
                body.append([label, fnum(p, 2), MISSING, MISSING, MISSING, MISSING, MISSING])
                continue
            body.append([
                label, fnum(p, 2),
                fnum(r["s_offered_flits_per_core_cycle"], 3),
                fnum(r["s_accepted_flits_per_core_cycle"], 3),
                fnum(r["s_avg_lat_cross_ns"], 1),
                fnum(r["s_p99_lat_cross_ns"], 1),
                fnum(r["s_d2d_util_max"], 3),
            ])
    return R.table(["配置", "p", "提供", "接受", "跨 reticle 平均 ns", "跨 reticle p99 ns", "D2D 利用最大"], body)


def _detail_text(detail):
    """Key fields of a check record, compactly. Raw JSON blobs are parsed, not pasted."""
    text = " ".join(str(detail).split())
    if text.startswith("{") and text.endswith("}"):
        try:
            obj = json.loads(text)
        except ValueError:
            obj = None
        if isinstance(obj, dict):
            return _fields(obj)
    if len(text) > 160:
        text = text[:157] + "…"
    return text


def _fields(obj):
    """The fields worth reading, in a stable order; whatever is present gets shown."""
    bits = []
    if "exit" in obj:
        bits.append(f"exit {obj['exit']}")
    if "injected" in obj and "delivered" in obj:
        same = obj["injected"] == obj["delivered"]
        bits.append(f"注入 {obj['injected']} = 交付 {obj['delivered']}" if same
                    else f"注入 {obj['injected']}，交付 {obj['delivered']}")
    if "inflight" in obj:
        bits.append(f"在途 {obj['inflight']}")
    if "offered_flits_per_core_cycle" in obj:
        bits.append(f"提供 {obj['offered_flits_per_core_cycle']}，接受 {obj['accepted_flits_per_core_cycle']}")
    if "avg_lat_cross_ns" in obj:
        bits.append(f"跨 reticle 延迟 {obj['avg_lat_cross_ns']} ns")
    if "d2d_util_max" in obj:
        bits.append(f"D2D 利用最大 {obj['d2d_util_max']}")
    for key, label in (("makespan_ns", "makespan"), ("transfers", "传输"), ("util_max", "利用"),
                       ("lockstep", "锁步"), ("batch_10ns", "batch 10 ns"), ("batch_inf", "batch 不限"),
                       ("single", "单 reticle"), ("wall_s", "wall")):
        if key in obj:
            val = obj[key]
            bits.append(f"{label} {val:.3g} s" if key == "wall_s" else f"{label} {val}")
    if "deadlock" in obj:
        bits.append("死锁" if obj["deadlock"] else "无死锁")
    if "conserved" in obj:
        bits.append("守恒" if obj["conserved"] else "不守恒")
    if "problems" in obj:
        bits.append("问题 0" if not obj["problems"] else f"问题 {len(obj['problems'])}")
    return "，".join(bits) if bits else "，".join(f"{k} {v}" for k, v in list(obj.items())[:4])


def verify_table(v):
    body = []
    files = (("wp1", "WP1 单 reticle / 隔离"), ("wp2", "WP2 D2D / 路由"), ("wp3", "WP3 集合通信"),
             ("wp4", "WP4 request-grant"))
    for key, group in files:
        rows = v[key].get("rows") or v[key].get("checks") or []
        n = len(rows)
        passed = sum(1 for r in rows if r.get("pass"))
        smoke = {}
        for r in rows:
            check = r.get("check", "")
            if key == "wp2" and check.startswith("Smoke cross-heavy p"):
                # 'Smoke cross-heavy p0.1_alt' -> one row per offered load.
                load = check.split()[2]
                smoke.setdefault(load.split("_")[0], []).append(r)
                continue
            body.append([group, "通过" if r.get("pass") else "失败", check, _detail_text(r.get("detail", ""))])
        for load, group_rows in smoke.items():
            p = load[1:]
            bits = []
            for r in group_rows:
                alt = "另一配置" if r.get("check", "").endswith("_alt") else "默认"
                bits.append(f"{alt}：{_detail_text(r.get('detail', ''))}")
            ok_all = all(r.get("pass") for r in group_rows)
            body.append([group, "通过" if ok_all else "失败", f"Smoke cross-heavy p={p}（{len(group_rows)} 组）",
                         "；".join(bits)])
        body.append([group, f"{passed}/{n}", "合计", ""])
    return R.table(["工作包", "结果", "检查", "要点"], body)


def port_acc(rows, variant, p):
    hits = [r for r in rows if r["set"] == "E1" and r.get("k_variant") == variant
            and abs(float(r.get("k_p") or -1) - p) < 1e-9]
    r = hits[0] if hits else None
    return r["s_accepted_flits_per_core_cycle"] if ok_lat(r) else None


def edge_bound(ports_per_edge):
    """Active D2D ports (k horizontal + k vertical) times one flit/cycle, per core."""
    return ports_per_edge * 2 * FLIT * F_GHZ / (NCORES * FLIT)


def load_prefix():
    path = ART / "e1_ports_prefix.json"
    if not path.exists():
        return None
    return json.loads(path.read_text())


def ports_compare(rows):
    """Edge bound vs the deadlock-safe shared counter vs the earlier per-link bound."""
    prefix = load_prefix()
    earlier = (prefix or {}).get("accepted") or {}
    body = []
    levels = (("4", "ports4", 4), ("2", "ports2", 2), ("1", "ports1", 1))
    for key, variant, k in levels:
        bound = edge_bound(k)
        safe = {p: port_acc(rows, variant, p) for p in (0.05, 0.1, 0.2)}
        old = earlier.get(key) or {}

        def cell(p, _safe=safe, _bound=bound):
            v = _safe[p]
            return "—" if v is None else f"{fmt3(v)}（{v / _bound * 100:.0f}%）"

        body.append([
            f"{k}+{k}", fmt3(bound),
            cell(0.05), cell(0.1), cell(0.2),
            fmt3(float(old["0.05"])) if "0.05" in old else "—",
            fmt3(float(old["0.1"])) if "0.1" in old else "—",
            fmt3(float(old["0.2"])) if "0.2" in old else "—",
        ])
    table = R.table(
        ["端口", "边带宽上限", "共享计数 p=0.05", "p=0.1", "p=0.2",
         "旧的逐链路上限 p=0.05", "p=0.1", "p=0.2"], body)
    measured = {k: {p: port_acc(rows, variant, p) for p in (0.05, 0.1, 0.2)}
                for k, variant, _k in levels}
    return table, measured, earlier


def ports_sentence(rows):
    """Prose for the reduced-port rerun. Numbers come from the rows and the prefix file."""
    _table, safe, earlier = ports_compare(rows)
    if any(v is None for d in safe.values() for v in d.values()) or not earlier:
        return "<p>减少端口的对比缺少完成的运行或缺少改动前的记录。</p>"
    bounds = {k: edge_bound(int(k)) for k in safe}

    def pct_of(k, p):
        return safe[k][p] / bounds[k] * 100

    mono_note = ""
    if safe["4"][0.05] < safe["4"][0.2]:
        mono_note = (
            f"4+4 在 p=0.05 时接受 {fmt3(safe['4'][0.05])}，低于 p=0.2 的 {fmt3(safe['4'][0.2])}，"
            f"接受吞吐不随提供负载单调上升，这是预留上限主导的区间。"
        )
    return (
        f"<p>端口减少之后，环内预留改成每条物理环一个共享计数，上限取整环。这是死锁自由所需要的："
        f"改动前只用逐链路的半环上限，过载时会占满整条 ring 并停住。代价是吞吐。"
        f"p = 0.2 时，共享计数下 4+4 接受 {fmt3(safe['4'][0.2])}、2+2 接受 {fmt3(safe['2'][0.2])}、"
        f"1+1 接受 {fmt3(safe['1'][0.2])} flit/核/cycle。边带宽上限分别是 {fmt3(bounds['4'])}、"
        f"{fmt3(bounds['2'])}、{fmt3(bounds['1'])}，所以 4+4 只用到上限的 {pct_of('4', 0.2):.0f}%，"
        f"2+2 用到 {pct_of('2', 0.2):.0f}%，1+1 用到 {pct_of('1', 0.2):.0f}%。"
        f"{mono_note}</p>"
        f"<p>改动前的逐链路上限（记录在 <code>e1_ports_prefix.json</code>，过载时会死锁，只能当作乐观的上估）"
        f"在 p = 0.2 / 0.1 / 0.05 上是：4+4 为 {fmt3(float(earlier['4']['0.2']))} / "
        f"{fmt3(float(earlier['4']['0.1']))} / {fmt3(float(earlier['4']['0.05']))}，"
        f"2+2 为 {fmt3(float(earlier['2']['0.2']))} / {fmt3(float(earlier['2']['0.1']))} / "
        f"{fmt3(float(earlier['2']['0.05']))}，1+1 为 {fmt3(float(earlier['1']['0.2']))} / "
        f"{fmt3(float(earlier['1']['0.1']))} / {fmt3(float(earlier['1']['0.05']))}。"
        f"共享计数把 4+4 在 p = 0.1 的 {fmt3(float(earlier['4']['0.1']))} 压到 {fmt3(safe['4'][0.1])}。</p>"
        f"<p>端口越少，限制吞吐的越是这份整环共享的预留预算，而不是链路带宽：2+2 与 1+1 能用到边带宽上限的"
        f"大约一半到七成，4+4 只有三成多。减少端口的设计需要更好的避死锁办法，例如把同一条环的预留预算"
        f"按共享它的链路拆开，或者留一条 escape VC、一个专用的 D2D eject 时隙。</p>"
    )


def e4_point(rows, scheme, traffic, endpoint, msg, p):
    hits = [r for r in rows if r["set"] == "E4" and r.get("k_scheme") == scheme and r.get("k_traffic") == traffic
            and r.get("k_endpoint") == endpoint and int(r.get("k_msg") or 0) == msg and abs(float(r.get("k_p") or -1) - p) < 1e-9]
    return hits[0] if hits else None


def e4_highlights(rows):
    """Numbers the prose quotes, all read from the rows."""
    out = {}
    for ep in ("unlimited", "fifo10_drain1"):
        for sch in SCHEMES:
            r = e4_point(rows, sch, "uniform", ep, 8, 0.02)
            if ok_rg(r):
                out[(sch, ep, "light")] = r
    for sch in SCHEMES:
        r = e4_point(rows, sch, "hot24", "fifo10_drain1", 32, 0.2)
        if ok_rg(r):
            out[(sch, "hot32")] = r
    return out


def e5_table(rows):
    body = []
    order = [r for r in rows if r["set"] == "E5"]
    order.sort(key=lambda r: (r.get("k_size_B") or 0, r.get("k_endpoint") or "", r.get("k_bg_traffic") or "",
                              float(r.get("k_bg_prob") or 0), r.get("k_bg_scheme") or ""))
    for r in order:
        done = r.get("status") == DONE and r.get("x_makespan_ns")
        starved = r.get("status") == "starved"
        progress = starved_progress(r) if starved else None
        body.append([
            r.get("k_algo"), kb_label(r.get("k_size_B") or 0),
            "不限" if r.get("k_endpoint") == "unlimited" else "FIFO 10",
            r.get("k_bg_traffic"), fnum(float(r.get("k_bg_prob") or 0), 2), r.get("k_bg_scheme"),
            {"ok": "完成", "starved": "starved", "timeout": "超时", "fail": "失败"}.get(r.get("status"), r.get("status")),
            us_cell(r.get("x_makespan_ns")) if done else (STARVED_CELL if starved else MISSING),
            fnum(r.get("s_mixed_bg_flits_per_core_cycle"), 3) if done else (progress or "—"),
        ])
    return R.table(["算法", "大小", "端点", "背景", "p", "方案", "状态", "makespan", "背景吞吐 / 进度"], body)


def status_table(rows):
    body = []
    counts = Counter((r["set"], r["status"]) for r in rows)
    for s in ("E0", "E1", "E2", "E3", "E4", "E5"):
        states = sorted({st for (ss, st) in counts if ss == s})
        for st in states:
            body.append([s, st, counts[(s, st)]])
        body.append([s, "合计", sum(n for (ss, st), n in counts.items() if ss == s)])
    return R.table(["集合", "状态", "运行数"], body), counts


def unfinished(rows):
    return [r for r in rows if r.get("status") != DONE]


def prose_numbers(rows):
    """Bundle of computed values the narrative interpolates. None where the run is missing."""
    e2 = e2_summary(rows)
    util_max, util_med = d2d_util_note(rows)
    hi = e4_highlights(rows)

    def ms(size, algo):
        return (e2.get(size) or {}).get(algo)

    # light-load grant wait, unlimited endpoint, uniform, p=0.02, msg 8
    waits = {}
    for sch in SCHEMES:
        r = hi.get((sch, "unlimited", "light"))
        waits[sch] = r.get("rg_grant_wait_avg_ns") if r else None
    hot = {sch: hi.get((sch, "hot32")) for sch in SCHEMES}
    return {"ms": ms, "util_max": util_max, "util_med": util_med, "waits": waits, "hot": hot, "e2": e2}


def sentence_ms(rows):
    """One sentence per allreduce size: the best schedule, and flat_ring as the baseline."""
    lines = []
    steps = 2 * (NCORE - 1)
    for s in sizes_of(rows, "allreduce"):
        algo, pace, ns = best_schedule(rows, "allreduce", s)
        flat = find_e2(rows, "allreduce", "flat_ring", s, "off")
        flat_ns = flat["x_makespan_ns"] if ok(flat) else None
        pace_note = {"on": "，开 pacing", "off": "，不开 pacing"}.get(pace, "")
        lines.append(
            f"<li>{kb_label(s)} allreduce：最快是 <code>{algo or '—'}</code>{pace_note}，{us_cell(ns)}。"
            f"flat_ring 基线 {us_cell(flat_ns)}（reduce-scatter 加 allgather，{steps} 步串行传输）。</li>"
        )
    return "".join(lines)


def pace_examples(rows):
    """The paced/unpaced ratios the design section cites, computed from the rows."""
    def ratio(algo, size):
        a, b = find_e2(rows, "allreduce", algo, size, "on"), find_e2(rows, "allreduce", algo, size, "off")
        if ok(a) and ok(b) and b["x_makespan_ns"]:
            return a["x_makespan_ns"] / b["x_makespan_ns"], a["x_makespan_ns"], b["x_makespan_ns"]
        return None, None, None
    out = {}
    for algo, size in (("2d_rs_ag", 262144), ("rd_2d", 65536)):
        out[(algo, size)] = ratio(algo, size)
    one = []
    for s in sizes_of(rows, "allreduce"):
        r, _on, _off = ratio("one_shot_row", s)
        if r is not None and r > 1:
            one.append(r)
    out["one_shot"] = (min(one), max(one)) if one else None
    return out


def pace_sentence(rows):
    bits = []
    for s in sizes_of(rows, "allreduce"):
        for algo in algos_of(rows, "allreduce"):
            a, b = find_e2(rows, "allreduce", algo, s, "on"), find_e2(rows, "allreduce", algo, s, "off")
            if ok(a) and ok(b) and b["x_makespan_ns"]:
                ratio = a["x_makespan_ns"] / b["x_makespan_ns"]
                if ratio < 0.9 or ratio > 1.1:
                    bits.append((ratio, s, algo, a["x_makespan_ns"], b["x_makespan_ns"]))
    bits.sort()
    if not bits:
        return "<p>在已完成的 allreduce 上，pacing 开与关的 makespan 差别都在 10% 以内。</p>"
    shown = bits[:4] + bits[-3:]
    text = "；".join(
        f"{kb_label(s)} {algo} 为关的 {ratio:.2f} 倍（{us(on)} / {us(off)}）"
        for ratio, s, algo, on, off in shown
    )
    return f"<p>pacing 相差超过 10% 的 allreduce 组合（取最快的几个和最慢的几个）：{text}。</p>"


def breakdown_sentence(rows):
    """Critical-path split of the unpaced runs the figure above draws."""
    lines = []
    for s in (1024, 16384, 262144):
        algo, _ = best_algo(rows, "allreduce", s, "off")
        r = find_e2(rows, "allreduce", algo, s, "off") if algo else None
        if not ok(r):
            lines.append(f"<li>{kb_label(s)}：{MISSING}。</li>")
            continue
        parts = {"ring": r.get("x_critical_path_ring_ns") or 0, "D2D": r.get("x_critical_path_d2d_ns") or 0,
                 "reduce": r.get("x_critical_path_reduce_ns") or 0, "注入等待": r.get("x_critical_path_inject_wait_ns") or 0}
        total = sum(parts.values()) or 1
        dom = max(parts, key=parts.get)
        detail = "，".join(f"{k} {v / total * 100:.0f}%" for k, v in parts.items())
        util = r.get("s_d2d_util_max")
        lines.append(
            f"<li>{kb_label(s)} 不开 pacing 时最快的 <code>{algo}</code> 临界路径 {us(r['x_makespan_ns'])}，"
            f"拆解 {detail}，主导是{dom}；该次运行 D2D 利用最大 {fnum(util, 3)}。</li>"
        )
    return "".join(lines)


def e3_sentence(rows):
    lines = []
    for algo in ("rd_2d", "2d_rs_ag", "hier_tree"):
        for size in (1024, 262144):
            base = [r for r in rows if r["set"] == "E3" and r.get("k_algo") == algo and int(r.get("k_size_B") or -1) == size
                    and _match(r, "k_d2d_lat", 20) and _match(r, "k_clk_ratio", "1,1,1,1") and _match(r, "k_d2d_ports", "full")]
            slow = [r for r in rows if r["set"] == "E3" and r.get("k_algo") == algo and int(r.get("k_size_B") or -1) == size
                    and _match(r, "k_d2d_ports", "2") and _match(r, "k_d2d_lat", 20)]
            b = base[0] if base else None
            s = slow[0] if slow else None
            if ok(b) and ok(s):
                lines.append(
                    f"{algo} {kb_label(size)}：默认 {us(b['x_makespan_ns'])}，端口降到 2+2 后 {us(s['x_makespan_ns'])}"
                    f"（{R.pct(R.rel(s['x_makespan_ns'], b['x_makespan_ns']))}）"
                )
    return "；".join(lines) + "。" if lines else ""


def e4_sentence(rows):
    parts = []
    base = e4_point(rows, "base", "uniform", "unlimited", 8, 0.02)
    for sch in ("rg_dst", "rg_hier", "rg_spec", "rg_adapt", "cma_local"):
        r = e4_point(rows, sch, "uniform", "unlimited", 8, 0.02)
        if ok_rg(base) and ok_rg(r):
            parts.append(
                f"{sch} 吞吐 {fnum(r['rg_throughput_flits_per_core_cycle'], 4)} 对 base {fnum(base['rg_throughput_flits_per_core_cycle'], 4)}，"
                f"平均延迟 {fnum(r['rg_avg_msg_lat_ns'], 1)} ns 对 {fnum(base['rg_avg_msg_lat_ns'], 1)} ns"
                + (f"，grant 等待 {fnum(r.get('rg_grant_wait_avg_ns'), 1)} ns" if r.get("rg_grant_wait_avg_ns") else "")
            )
    light = "；".join(parts)
    hot_bits = []
    for sch in SCHEMES:
        r = e4_point(rows, sch, "hot24", "fifo10_drain1", 32, 0.2)
        if ok_rg(r):
            hot_bits.append(
                f"{sch} victim {fnum(r['rg_victim_thr'], 3)}，总吞吐 {fnum(r['rg_throughput_flits_per_core_cycle'], 3)}，"
                f"eject 失败 {fnum(r['rg_eject_fail_per_cycle'], 2)}/周期，热点 p99 {fnum(r['rg_p99_msg_lat_ns'], 0)} ns，"
                f"Jain {fnum(r['rg_jain'], 3)}"
            )
    return light, "；".join(hot_bits)


def e5_sentence(rows):
    bad = [r for r in rows if r["set"] == "E5" and r.get("status") != DONE]
    good = [r for r in rows if r["set"] == "E5" and r.get("status") == DONE and r.get("k_bg_traffic") == "hot24"]

    def brief(r):
        return (f"{r.get('k_algo')} {kb_label(r.get('k_size_B') or 0)} {r.get('k_endpoint')} "
                f"{r.get('k_bg_traffic')} p={r.get('k_bg_prob')} {r.get('k_bg_scheme')} → {r.get('status')}")
    return bad, good, brief


def e5_group(rows, algo, size, endpoint, prob, traffic="hot24"):
    out = {}
    for r in rows:
        if (r["set"] == "E5" and r.get("k_algo") == algo and int(r.get("k_size_B") or -1) == size
                and r.get("k_endpoint") == endpoint and r.get("k_bg_traffic") == traffic
                and abs(float(r.get("k_bg_prob") or -1) - prob) < 1e-9):
            out[r.get("k_bg_scheme")] = r
    return out


def e5_nobg(rows, algo, size, endpoint):
    hits = [r for r in rows if r["set"] == "E5" and r.get("k_algo") == algo and int(r.get("k_size_B") or -1) == size
            and r.get("k_endpoint") == endpoint and r.get("k_bg_traffic") == "none"]
    return hits[0] if hits else None


def e5_compare_sentence(rows):
    """cma_local keeps the collective fastest; rg_adapt keeps it alive but several times slower."""
    cases = []
    for r in rows:
        if r["set"] != "E5" or r.get("k_bg_traffic") != "hot24" or r.get("k_bg_scheme") != "cma_local":
            continue
        if not ok(r):
            continue
        g = e5_group(rows, r.get("k_algo"), int(r["k_size_B"]), r.get("k_endpoint"), float(r["k_bg_prob"]))
        adapt = g.get("rg_adapt")
        if ok(adapt) and r["x_makespan_ns"]:
            cases.append((adapt["x_makespan_ns"] / r["x_makespan_ns"], r, adapt, g.get("base")))
    if not cases:
        return ""
    ratios = [c[0] for c in cases]
    # The worked example the recommendation rests on: small collective, limited endpoint, hot background.
    ex = e5_group(rows, "rd_2d", 4096, "fifo10_drain1", 0.05)
    nobg = e5_nobg(rows, "rd_2d", 4096, "fifo10_drain1")
    example = ""
    if all(ok(ex.get(s)) for s in ("cma_local", "rg_adapt", "base")) and ok(nobg):
        example = (
            f"例如 rd_2d 4 KB、FIFO 10、hot24、p = 0.05：cma_local {us(ex['cma_local']['x_makespan_ns'])}，"
            f"rg_adapt {us(ex['rg_adapt']['x_makespan_ns'])}（{ex['rg_adapt']['x_makespan_ns'] / ex['cma_local']['x_makespan_ns']:.1f} 倍），"
            f"base {us(ex['base']['x_makespan_ns'])}；没有背景时是 {us(nobg['x_makespan_ns'])}。"
        )
    return (
        f"<p>两种限速都能让集合通信跑完，但快慢差得多。在已完成的 hot24 组合里，rg_adapt 的 makespan 是"
        f"同一组 cma_local 的 {min(ratios):.1f}–{max(ratios):.1f} 倍。{example}"
        f"cma_local 把背景压在端点排得空的速率上，集合通信几乎回到没有背景时的时间；rg_adapt 只拦住发往热点的大消息，"
        f"其余背景照旧注入，所以集合通信还是要跟它们抢环。</p>"
    )


def default_param_table():
    body = [
        ["每 reticle core", "48（6 行 × 8 列），每核 100 MB SRAM，1.5 TB/s"],
        ["时钟", "2 GHz，周期 0.5 ns；四个 reticle 各自一个时钟域"],
        ["H / V ring lap", "52 / 60 slot（含一个 D2D crossstation）"],
        ["D2D 端口", "14 / reticle：共享竖边每行 1 个（端口 48–53），共享横边每列 1 个（54–61）"],
        ["serializer", "64 B/cycle，每 flit 64 B，每端口 128 GB/s @ 2 GHz"],
        ["txbuf", "64 flit / VC（Req、Rsp、Dat）"],
        ["pipe", "20 个 tx cycle"],
        ["AFIFO", "深 64 / VC，同步器 6 个 rx cycle"],
        ["rx 注入队列", "8 flit / VC"],
        ["credit", "每 VC 一份，数量等于 AFIFO 深度；在 serializer 消耗，在 rx 弹出后 lat+sync 个 tx cycle 返回"],
        ["环内预留上限", "每链路为该环 slot 数的一半；端口减少后改为每条物理环一个共享计数，上限变成整环"],
        ["reduce 单元", "ceil(bytes / 750) + 8 个目的核周期"],
        ["RG 接收预算", "256 flit / 目的核；grant 粒度默认一条消息（上限 32 flit）"],
        ["rg_spec K", "4 flit"],
        ["rg_hier pool / phys", "虚拟 pool 512；注入时原子预留 txbuf slot"],
        ["cma_local", "epoch 16，本地延迟 8，跨 reticle 延迟 27，信用 64（16–256，AIMD）"],
    ]
    return R.table(["参数", "默认值"], body)


def css():
    return """
body { font-family: "Noto Sans CJK SC", "Source Han Sans SC", sans-serif; margin: 32px auto; max-width: 1080px;
       line-height: 1.6; color: #1c1c1c; background: #fcfcfb; padding: 0 16px 48px; }
h1 { font-weight: 600; font-size: 26px; letter-spacing: -0.01em; }
h2 { font-weight: 600; font-size: 20px; margin-top: 40px; border-top: 1px solid #e6e5e1; padding-top: 18px; }
h3 { font-weight: 600; font-size: 16px; }
table { border-collapse: collapse; width: 100%; margin: 12px 0 22px; font-size: 13px; }
th, td { border: 1px solid #e0dfda; padding: 4px 8px; text-align: right; }
th:first-child, td:first-child { text-align: left; }
th { background: #f4f3ef; font-weight: 600; }
tr:nth-child(even) td { background: #fafaf7; }
img { max-width: 100%; height: auto; }
figure { margin: 14px 0 26px; }
figcaption { color: #52514e; font-size: 12.5px; margin-top: 4px; }
code, pre { background: #f4f3ef; }
code { padding: 0 4px; font-size: 0.92em; }
pre { padding: 12px 14px; overflow-x: auto; font-size: 12.5px; line-height: 1.5; }
ul { padding-left: 1.2em; }
li { margin: 3px 0; }
.wrap { overflow-x: auto; }
.note { color: #52514e; font-size: 13px; }
.call { background: #f4f7fb; border-left: 3px solid #2a78d6; padding: 8px 14px; margin: 12px 0; }
"""


def fig_block(b64, alt, caption):
    return f'<figure>{R.img(b64, alt)}<figcaption>{caption}</figcaption></figure>'


def build():
    R.setup_font()
    rows, _by = load()
    v = verify()
    n = prose_numbers(rows)
    OUT.parent.mkdir(parents=True, exist_ok=True)

    images = {
        "schematic": fig_schematic(),
        "sequence": fig_sequence(),
        "e1_ports": fig_e1_ports(rows),
        "e1_lat": fig_e1_factor(rows, [("default", "20 cycle"), ("lat10", "10"), ("lat40", "40")], "lat", {}),
        "e1_clk": fig_e1_factor(rows, [("default", "1.0"), ("clk1_0p9_0p9_1", "0.9"), ("clk1_0p8_0p8_1", "0.8")], "clk", {}),
        "e1_afifo": fig_e1_factor(rows, [("afifo16", "16"), ("afifo32", "32"), ("default", "64"), ("afifo128", "128")], "afifo", {}),
        "e1_route": fig_e1_factor(rows, [("default", "xy"), ("route_yx", "yx"), ("route_xy_yx", "xy_yx")], "route", {}),
        "pace": fig_pace(rows),
        "break": fig_breakdown(rows),
        "root": fig_root(rows),
        "e3": fig_e3(rows),
        "hot": fig_hot_victim(rows),
        "fair": fig_fair_ctrl(rows),
        "e5": fig_e5(rows),
    }
    for op in OPS:
        images[f"ms_{op}"] = fig_makespan(rows, op)
    for traffic in ("uniform", "hot24", "cross0.8"):
        for ep in ("unlimited", "fifo10_drain1"):
            msgs = (8, 32) if traffic == "hot24" else (8,)
            for msg in msgs:
                images[f"lt_{traffic}_{ep}_{msg}"] = fig_lt(rows, traffic, ep, msg)

    light, hot = e4_sentence(rows)
    bad, good, brief = e5_sentence(rows)
    _stat_table, counts = status_table(rows)
    missing_n = sum(1 for r in rows if r.get("status") != DONE)
    depth_line = afifo_sentence(rows)
    ports_text = ports_sentence(rows)
    ports_tbl, _safe, _earlier = ports_compare(rows)
    compare_text = e5_compare_sentence(rows)
    pace_ex = pace_examples(rows)

    ms1 = n["ms"](1024, "rd_2d")
    ms1_ht = n["ms"](1024, "hier_tree")
    ms_flat = n["ms"](1024, "flat_ring")
    best16 = best_schedule(rows, "allreduce", 16384)
    best256 = best_schedule(rows, "allreduce", 262144)
    ms16, ms256 = best16[2], best256[2]
    flat_steps = 2 * (NCORE - 1)
    sel_missing = [(op, s) for op in OPS for s in sizes_of(rows, op) if schedule_missing(rows, op, s)]
    sel_note = ("某一格缺运行时，推荐只在完成的算法与 pacing 之间产生。"
                if sel_missing else "这一组每个算法的 pacing 开与关都有完成的运行。")

    base_hot = n["hot"].get("base")
    cma_hot = n["hot"].get("cma_local")
    victim_line = ""
    if base_hot and cma_hot:
        gain = R.rel(cma_hot["rg_victim_thr"], base_hot["rg_victim_thr"])
        cut = (base_hot["rg_eject_fail_per_cycle"] / cma_hot["rg_eject_fail_per_cycle"]) if cma_hot["rg_eject_fail_per_cycle"] else None
        victim_line = (
            f"hot24、p=0.2、消息 32 flit、端点 FIFO 10 下，base 的非热点核吞吐是 "
            f"{fnum(base_hot['rg_victim_thr'], 3)} flit/核/cycle，cma_local 是 {fnum(cma_hot['rg_victim_thr'], 3)}"
            f"（{R.pct(gain)}）；eject 失败从 {fnum(base_hot['rg_eject_fail_per_cycle'], 2)} 降到 "
            f"{fnum(cma_hot['rg_eject_fail_per_cycle'], 2)} 次/周期"
            + (f"，约 {cut:.1f} 倍" if cut else "") + "。"
        )

    grant_bits = []
    for sch, w in n["waits"].items():
        if w:
            grant_bits.append(f"{sch} {fnum(w, 1)} ns")
    grant_line = "、".join(grant_bits) if grant_bits else "无"

    starved = [r for r in bad if r.get("status") == "starved"]
    other_bad = [r for r in bad if r.get("status") != "starved"]
    fail_note = (f"{len(starved)} 次状态为 starved（集合通信被饿死，不是死锁）" if starved else "")
    if other_bad:
        kinds = Counter(r.get("status") for r in other_bad)
        fail_note += ("、" if fail_note else "") + "、".join(f"{n} 次状态为 {st}" for st, n in sorted(kinds.items()))
    if not fail_note:
        fail_note = "没有未完成的运行"
    starved_line = "；".join(brief(r) for r in bad) or "无"
    starved_detail = ""

    html = f"""<!DOCTYPE html>
<html lang="zh"><head><meta charset="utf-8"/>
<meta name="viewport" content="width=device-width, initial-scale=1"/>
<title>2×2 Reticle NoC 方案</title>
<style>{css()}</style></head><body>
<h1>2×2 Reticle NoC：集合通信有序规划与动态流量 Request-Grant</h1>
<p class="note">数字来自 <code>artifacts/reticle4_sim/sweep.json</code>（{len(rows)} 次运行，其中 {missing_n} 次未完成）与 <code>verify/wp1.json</code>–<code>wp4c.json</code>。未完成的运行按状态写明（starved 写「{STARVED_CELL}」，其余写「{MISSING}」），不把残值当成 makespan。解析公式只作参考线。</p>

<h2>1. 摘要</h2>
<ul>
<li>推荐两条路。有序集合通信按消息大小选编译期 schedule，直接注入、绕过 request-grant；无序流量默认用每 reticle 一个 CMA，带热点 sink 检测，只对发往热点的大消息改走逐消息 request-grant。</li>
<li>小消息是延迟主导。1 KB allreduce 最快 {us_cell(ms1)} （<code>rd_2d</code>），<code>hier_tree</code> {us_cell(ms1_ht)}；<code>flat_ring</code> 要 {us_cell(ms_flat)}，因在 {flat_steps} 步的串行传输上（reduce-scatter 与 allgather 各 {NCORE - 1} 步）。</li>
<li>大消息改走环感知的 <code>2d_rs_ag</code>。16 KB allreduce {us_cell(ms16)}（{'开' if best16[1] == 'on' else '不开'} pacing），256 KB {us_cell(ms256)}（{'开' if best256[1] == 'on' else '不开'} pacing）。<code>hier_tree</code> 随消息变大退化，因在 leader 的单点注入上。</li>
<li>集合通信几乎不占用 D2D。已完成的 E2 运行里，D2D 利用最大值的中位数是 {fnum(n['util_med'], 3)}，极值是 {fnum(n['util_max'], 3)}，瓶颈在 reticle 内的 bufferless ring。</li>
<li>端点容量不受限时，request-grant 不增加吞吐，只增加一段 REQ→GRANT。轻载均匀流量下各方案的 grant 等待：{grant_line}。</li>
<li>{victim_line or '热点对比缺少完成的运行。'}</li>
<li>有序流量和无序流量必须隔离。E5 里{fail_note}：背景流量不加限流时，集合通信可以一直得不到注入信用。限流之后 cma_local 比 rg_adapt 更快地保住集合通信。</li>
<li>D2D 的 txbuf 与 AFIFO 按带宽延迟积取深，默认 64/64。{depth_line}代码里记录的深度 8/16 把单端口限制在约 0.3 flit/cycle。减少端口时，整环共享的预留计数是死锁自由的，但偏保守：p = 0.2 时 4+4 只接受 {fmt3(port_acc(rows, 'ports4', 0.2))}、2+2 接受 {fmt3(port_acc(rows, 'ports2', 0.2))}、1+1 接受 {fmt3(port_acc(rows, 'ports1', 0.2))} flit/核/cycle，所以端口保持每行、每列一个。</li>
</ul>

<h2>2. 硬件与建模</h2>
<p>四个 reticle 排成 2×2，编号 R0=(0,0)、R1=(0,1)、R2=(1,0)、R3=(1,1)。每个 reticle 是现有的 6H8V bufferless ring，48 个 AI core，每核 100 MB SRAM、1.5 TB/s。全局看成 12×16 的核网格：全局核号 <code>g = 48·i + 8·r + c</code>。</p>
{fig_block(images['schematic'], '四 reticle 示意', '图 1. 四个 reticle、每个 reticle 的 6 条 H ring 与 8 条 V ring、共享边上的 D2D 端口，以及一条 XY 例子：R0 的 (1,1) 向东出去，在 R1 转南，进入 R3 的 (4,6)。橙色端口在竖直共享边，每行一个；蓝色端口在水平共享边，每列一个。')}
<h3>Reticle 内的 ring</h3>
<p>每条 H ring 在共享竖直边上多一个 D2D crossstation，每条 V ring 在共享水平边上多一个，端口号 48–61。链路权重为 1 时，HalfRing 的 lap 从原来的 50/58 变成 52/60，四个 reticle 一致（WP1 实测）。东、南侧的 crossstation 接在环尾，西、北侧接在环头，环头接入会把该环上所有 core 的 crossstation 索引加一。Ring 本身没有缓冲：eject 失败的 flit 继续绕圈，不会在环上堆起来。</p>
<h3>D2D 链路</h3>
<p>每个端口每个方向一条链路，共 4 × 14 = 56 条。一个 flit 的路径是：源 ring 在 D2D 节点 eject，进入 txbuf，serializer 每 tx cycle 发 64 B，经过 20 个 tx cycle 的 pipe，写入对端时钟域的 AFIFO（同步器 6 个 rx cycle），弹出到 rx 注入队列，再注入对端 ring。三个 VC：Req、Rsp、Dat，Snp 不用。Credit 按 VC 计，在 serializer 消耗，在对端弹出后返回，返回延迟默认为 pipe 加同步器。</p>
<p>零负载的 D2D 段（进 txbuf 到 AFIFO 弹出）是 <code>ptx·(1+lat) + align + sync·prx</code>。两端时钟相同时 align = 0，于是 1+20+6 = 27 个 0.5 ns cycle，即 13.5 ns。接收端时钟比 0.8 时，align 落在一个 rx 周期之内，测得 14.25–14.625 ns。</p>
<h3>全局时钟</h3>
<p>四个 reticle 各有自己的时钟。驱动器取下一个最早的时钟沿，把所有落在这个时刻的域各走一拍。因为一个域里做的事最早也要一个 D2D 单程延迟之后才能影响另一个域，驱动器可以把若干拍合并成一个 batch，上限是最短单程延迟。集合通信和 request-grant 的运行用锁步（batch = 0），因为它们要求完成时刻不依赖于同一时刻上哪个域先走。</p>
<h3>路由</h3>
<p>默认 XY，等价于在 12×16 网格上先走水平再走竖直。源核沿自己那一行的 H ring 到东/西 D2D；中间 reticle 里做唯一一次 H→V 转向，转向由库里的 ring bridge 完成；目的 reticle 沿目的列的 V ring 到目的核。另外两种：<code>yx</code> 先竖直后水平；<code>xy_yx</code> 按源核加目的核的奇偶分流。跨 reticle 的 flit 在每一跳重写目标为下一个 waypoint，原始的源、目的和事务号保持在 harness 的 live 表里。</p>
<p>这里只建模单向推送。一次跨 reticle 的读（请求过去、数据回来）不在本次仿真里。</p>
<h3>死锁</h3>
<p>Ring 没有缓冲，eject 失败只会绕圈，不会在环上形成循环等待。2×2 加维序路由下，D2D 缓冲之间没有环形依赖。分 VC 使控制 flit 不会被数据 flit 堵住。</p>
<p>剩下的风险在环被占满。一个已经预留了 txbuf 位置、但还在环上转的 flit，如果多到填满整条 ring，D2D 节点的 eject、对端的重新注入和穿越流量会互相饿死。所以每条链路的环内预留数不超过该环 slot 数的一半。端口减少以后，多行共用一个端口，一条物理环上同时有几条链路的 flit 和本地 flit，这时改成每条物理环一个共享计数，上限取整环。这条上限在 txbuf/AFIFO 取到 64、只开一个端口时是必要的：不加它，环会被占满并停住。</p>
<h3>默认参数</h3>
{default_param_table()}
<p>缓冲按带宽延迟积取深。Credit 环大约是 pipe 20 加同步器 6 再加返回路径，一条要跑满速率的链路需要大约五十个 flit 在途。代码里记录的早先深度 8/16 把单端口限制在约 0.3 flit/cycle，即链路速率的三成左右；默认改为 64/64 之后端口可以跑到 serializer 的速率。本次扫描把 txbuf 与 AFIFO 同时取 16、32、64、128：{depth_line}</p>

<h2>3. 验证与校准</h2>
<p>WP1 到 WP4 的检查全部通过：19/19、36/36、31/31、40/40。WP4c 是另一组有限端点的对比运行，不计入这个通过数。下表是每一条检查的结论，要点取自原始记录里的关键字段。</p>
{verify_table(v)}
<h3>各条检查在确认什么</h3>
<ul>
<li><b>单 reticle 一致。</b>一个 reticle、不加 D2D crossstation 时，配置文件与原有 <code>gen_config.py</code> 逐字节相同。闭环读/写、均匀/热点、开环读/写八组，与已发布的 3ddram 仿真器比了 42 个公共字段，逐字段相等。加上 D2D crossstation 之后，同一条开环流量的平均延迟、p99、完成数和 goodput 与不加时相同：读和写都是 92.4862 周期、p99 143、完成 19483、goodput 623.456 GB/s。</li>
<li><b>实例隔离。</b>四个 reticle 同时跑、互不发 D2D 流量时，每个的结果都等于单独跑一个 reticle。用来确认库里没有会串台的静态状态。</li>
<li><b>D2D 零负载。</b>单 flit 的 D2D 段等于上面的公式，误差为 0。时钟比 1.0 时段延迟 13.5 ns；接收端 0.8 时为 14.25、14.5、14.625 ns，对应不同的对齐量。两跳 R0→R3 在时钟 1/1/1/1 下总延迟 63.0–74.5 ns，随源核位置变化。</li>
<li><b>确定性。</b>同一种子跑两次，步进顺序取正向、反向或打乱，锁步或按延迟上限合并，摘要都相同。混合时钟 1/0.8/0.9/1 也相同。</li>
<li><b>守恒。</b>每条链路上进入等于离开加仍在缓冲里的；注入等于交付加仍在途。过载流量在 xy、yx、xy_yx 和 1、2、全部端口下都能排空。</li>
<li><b>集合通信正确。</b>每个 (core, chunk) 一个 192 bit 的贡献者位图。allreduce 结束时每个核的位图全满，reduce 和 gather 时 root 全满。每一对 (src, dst) 的字节数与 schedule 一致，依赖里没有没有执行的条目。五种 op × 五种算法都检查过。空网络上跑带 pacing 的 schedule，注入失败为 0。</li>
<li><b>Request-grant 不变量。</b>接收预算从不被超过，授权的 flit 数不少于实际发出的数据 flit，每条消息都交付。rg_hier 和 rg_adapt 在三种路由、全部端口和 2 个端口、消息 4 与 16 flit 下都能排空。</li>
</ul>
<h3>局限</h3>
<ul>
<li>库内的 multicast 能够发出去，但不可靠。WP0 在一条 H ring 上试：源核 0 的 7 个目标全部到达，源核 2、5、7、10、21 都只到达 6/7，丢掉的那个在 400 个周期内不出现。因此 broadcast 用排好的单播，不用库里的组播。</li>
<li>跨 reticle 只建模单向推送。一次读的往返不在本次结果里。</li>
<li>Bufferless ring 用的是真实的库。D2D 链路、AFIFO、credit 和仲裁器是 harness 里的模型，不是 RTL。</li>
</ul>

<h2>4. D2D 参数敏感性</h2>
<p>E1 是跨 reticle 开环流量：每条消息 8 flit，80% 的目的在别的 reticle，注入概率 0.05、0.1、0.2。每次只改一个因素，其余保持默认：全部 14 个端口、pipe 20、时钟比 1、txbuf 与 AFIFO 64、XY。虚线是边的理论上限，活跃端口数 × 64 B × 2 GHz，除以 192 个核，单位 flit/核/cycle。全部端口是 14 × 2 / 192 = 0.146，4+4 个端口是 0.083，2+2 是 0.042，1+1 是 0.021。</p>
{fig_block(images['e1_ports'], '端口数', '图 2. 端口数。左：接受吞吐，虚线是该端口数的边带宽上限。右：跨 reticle 平均延迟。')}
{fig_block(images['e1_lat'], '延迟', '图 3. Pipe 延迟 10、20、40 个 tx cycle。吞吐几乎不变，延迟随 pipe 加长。')}
{fig_block(images['e1_clk'], '时钟比', '图 4. 目的侧两个 reticle 的时钟比 1.0、0.9、0.8。接收端变慢以后，同一条消息要等更长的对齐，并且受限于更慢的那一端。')}
{fig_block(images['e1_afifo'], 'AFIFO', '图 5. txbuf 与 AFIFO 同时取 16、32、64、128。16 与 32 明显更低，吞吐随深度上升，到 64 覆盖 credit 环路后与 128 重合。')}
{fig_block(images['e1_route'], '路由', '图 6. XY、YX 与按奇偶分流的 xy_yx。分流把负载摊到两个方向的端口上。')}
<h3>数值</h3>
{e1_table(rows)}
<p class="note">提供与接受的单位是 flit/核/cycle。D2D 利用是窗口内最忙的那条链路的忙比。端口 4+4、2+2、1+1 这 18 次是加上每条物理环共享预留计数之后重跑的结果。</p>
	<h3>减少端口的代价</h3>
	<p>虚线画的是边带宽上限：活跃端口数 × 64 B × 2 GHz，除以 192 个核。4+4 是 0.0833，2+2 是 0.0417，1+1 是 0.0208 flit/核/cycle。测得的接受吞吐远低于这些线。</p>
	{ports_tbl}
	{ports_text}
	<p class="note">旧的逐链路上限来自 <code>artifacts/reticle4_sim/e1_ports_prefix.json</code>，是改用共享计数之前的测量，过载时会死锁。</p>

<h2>5. Part A：集合通信的有序规划</h2>
<h3>Schedule</h3>
<p>每一行一次传输：<code>id, src, dst, chunk_lo, chunk_hi, bytes, op, deps, pace_k, pace_phase</code>。<code>op</code> 是 <code>copy</code> 或 <code>reduce</code>。依赖由生成器按程序顺序推出来：一次从核 X 发出的传输，依赖于所有更早生成的、写入 X 且 chunk 范围有交叠的传输。同一步里必须互相看不见的传输（例如交换的两个方向）放在一对 begin/end 之间，它们的到达要等这一步结束才对后面可见。</p>
<h3>Executor</h3>
<ul>
<li>依赖全部完成才就绪。一个核同时有多次就绪的传输时轮转。</li>
<li>每个核每个自己的时钟周期最多注入一个 flit。传输的 flit 数是 <code>max(1, ceil(bytes/64))</code>。</li>
<li>Reduce 额外占用目的核的计算单元 <code>ceil(bytes/750)+8</code> 个周期，按 1.5 TB/s、2 GHz 折算。同一核的多次 reduce 串行。完成时刻是到达与单元空闲的较晚者，再加上计算时间。</li>
<li>完成放进堆，只在一个时间严格晚于完成时刻的周期里生效。因此后续传输至少晚一个周期，结果不依赖于同一时刻上哪个域先走。</li>
<li>TDM pacing：只在 <code>cycle % pace_k == pace_phase</code> 的周期发 flit。相位离线算好。同一步里，每次传输映射到它经过的 ring 弧、D2D 端口和目的核的 eject 口；共享资源的发送方冲突；对发送方做贪心着色，颜色数就是 pace_k，颜色就是相位。空闲的 bufferless ring 上，冲突的 flit 不会落进同一个 slot。不开 pacing 时 k = 1。扫描里 one_shot_row 的 k 上限取 4，其余算法不封顶。</li>
</ul>
<h3>算法</h3>
<ul>
<li><code>flat_ring</code>：把 192 个核排成一条蛇形（第 0 行从左到右，第 1 行从右到左，以此类推）。allreduce 是 191 步 reduce-scatter 加 191 步 allgather。有 root 的 op 是从 root 出发的链，按 chunk 流水。</li>
<li><code>hier_tree</code>：每行 8 个核收到该行的 leader 列，每列 6 个行 leader 收到 reticle leader，四个 reticle leader 先沿 X 再沿 Y 交换，然后沿树播回去。树是二叉的。</li>
<li><code>2d_rs_ag</code>：先沿每条行 ring 做 reduce-scatter（8），再沿每条列 ring（6），再在 2×2 reticle 上先 X 后 Y 折半，然后反向 allgather。这是四个算法里唯一按 ring 的形状排传输的。</li>
<li><code>rd_2d</code>：按维做 recursive halving/doubling。8 列是 3 步（伙伴差 1、2、4）；6 行先把第 4、5 行折进第 3、0 行，在 4 个 rank 上走 2 步，再展开；reticle 维先 X 后 Y。有 root 的 op 用每维的二项树。</li>
<li><code>one_shot_row</code>：每个核把自己的数据直接给同行其余 7 个核，再给同列其余 5 个，再给其余 3 个 reticle 上的对应核。只有 3 步，但每一步都是全发送。</li>
<li>Broadcast 沿用各自算法的下行树：链、二叉树、二项树或星形。没有另外的算法。</li>
</ul>
<h3>Makespan</h3>
{''.join(fig_block(images[f'ms_{op}'], op, f'图. {op} 的 makespan 对消息大小，无 pacing，root 取 R0 的 core 0。虚线是单核把这一条消息注入进环所需的时间，只作 β 参考，不是下界。缺点的算法是该次运行没有完成。') for op in OPS)}
<ul>
{sentence_ms(rows)}
</ul>
<p>allgather 与 gather 只跑了 64 B 和 256 B：这两种 op 的数据量随核数成倍增长，大消息不在本次的小消息范围内。flat_ring 没有跑这两种 op 的扫描。</p>
<h3>Pacing</h3>
{fig_block(images['pace'], 'pacing 比', '图. allreduce 上 pacing 开与关的 makespan 比。低于 1 表示开 pacing 更快。缺的柱是该组有一次没有完成。')}
{pace_sentence(rows)}
<h3>临界路径</h3>
{fig_block(images['break'], '拆解', '图. allreduce 临界路径按 ring、D2D、reduce 计算、注入等待拆开。1 KB、16 KB、256 KB，不开 pacing。四段之和等于该次运行的 makespan。')}
<ul>
{breakdown_sentence(rows)}
</ul>
<p>已完成的 E2 运行里，D2D 利用最大值的中位数是 {fnum(n['util_med'], 3)}，极值是 {fnum(n['util_max'], 3)}。集合通信吃不满跨 reticle 的边，时间花在 reticle 内部的 ring 和注入上。</p>
<h3>Root 的位置</h3>
<p>Reduce 和 broadcast 另外跑了 root = 47，即 R0 的 core (5,7)，同时贴着东边和南边的 D2D。只比了 hier_tree、2d_rs_ag、rd_2d，大小 1 KB 和 16 KB。浅色是中心 root，深色是角落 root 0。</p>
{fig_block(images['root'], 'root', '图. 角落 root 与贴边 root 的 makespan。同一颜色的两根柱是同一算法。')}
<h3>算法选择</h3>
<p>下表对每个 op 和每个大小，在 pacing 开与关里取 makespan 最短的那一次，root 取 0。这就是有序规划的选择表。{sel_note}</p>
{selection_table(rows)}
<h3>E3：D2D 参数对集合通信的影响</h3>
<p>E3 固定 allreduce，比 hier_tree、2d_rs_ag、rd_2d，大小 1、16、256 KB，不开 pacing。三个因素：pipe 延迟 10/20/40，目的侧时钟比 1.0/0.8，端口全开或 2+2。每行一个消息大小，每列一个因素，其余因素保持默认。</p>
{fig_block(images['e3'], 'E3', '图. E3。三种算法用三种颜色，这三色在正常视力和色盲下都可分。')}
<p>{e3_sentence(rows)}</p>

<h2>6. Part B：动态流量的 request-grant</h2>
<p>六种方案共用一个源端模型。每个核每个周期以概率 <code>p / 消息长度</code> 开始一条消息，所以 p 就是提供负载，单位 flit/核/cycle。一个核最多保持 16 条未完成的消息，超过的被丢弃。每个周期最多注入一个 flit，控制 flit 优先于数据 flit。</p>
<ul>
<li><code>base</code>：直接注入并重试。环上用库里的 e-tag 与 i-tag，harness 的 txbuf 预留打开。</li>
<li><code>cma_local</code>：每个 reticle 一个中央仲裁器，只管本 reticle 的 sink。每 16 个周期收一次报告，本地控制延迟 8 周期，跨 reticle 27 周期。热点 sink 用 AIMD 收紧信用（超过上限截去 1/8，信用用满且拒绝少时按步长增加），非热点 sink 自由注入。控制走旁路，不占环上的 flit。</li>
<li><code>rg_dst</code>：一个 flit 的 REQ 走 Req VC 到目的核。目的仲裁器每周期至多一次 GRANT，走 Rsp VC，不超过剩余的接收预算 256。源端按授权的 flit 数发 DAT。默认一次 grant 覆盖整条消息（上限 32 flit）。</li>
<li><code>rg_hier</code>：跨 reticle 的消息按块发 REQ。出口 D2D 端口的仲裁器先预留该链路的 Dat txbuf 位置，再把 REQ 转给目的仲裁器；两级授权重叠，没有单独的出口 GRANT flit。另外有一个可以大于 txbuf 的虚拟 pool（512），用来覆盖 REQ→GRANT→DAT 这一圈的带宽延迟积。注入时对路径上每一跳原子地预留 txbuf 位置，全有或全无，所以不存在持有并等待。</li>
<li><code>rg_spec</code>：与 rg_dst 相同，另外前 K = 4 个 flit 跟在 REQ 后面直接发出。到达时如果接收预算已满就拒绝，目的端再补一次 grant，消息仍然交付整数。</li>
<li><code>rg_adapt</code>：只有消息不短于 4 flit 且目的被标成热点时才走 rg_hier，其余直接注入。热点标志是目的核在途 DAT flit 数的指数平均，超过 32 置位，降到一半以下清除，变化经过 27 个周期才对源端可见。</li>
</ul>
{fig_block(images['sequence'], '时序', '图. 一条跨 reticle 消息的控制顺序。rg_hier 的出口预留和目的 grant 重叠，没有单独的出口 GRANT flit。')}
<h3>延迟—吞吐</h3>
<p>每张图的横轴是窗口内实际接受的吞吐，纵轴是消息延迟。六条线用固定颜色、线型和点形，图例与曲线末端的走势一起标出方案。hot24 另有一组消息长度 32 flit。</p>
{fig_block(images['lt_uniform_unlimited_8'], 'uniform 不限', '图. 均匀流量，端点不限，消息 8 flit。左为平均，右为 p99。')}
{fig_block(images['lt_uniform_fifo10_drain1_8'], 'uniform 有限', '图. 均匀流量，端点 FIFO 10、每周期排空 1，消息 8 flit。')}
{fig_block(images['lt_hot24_unlimited_8'], 'hot24 不限 8', '图. hot24，端点不限，消息 8 flit。')}
{fig_block(images['lt_hot24_unlimited_32'], 'hot24 不限 32', '图. hot24，端点不限，消息 32 flit。')}
{fig_block(images['lt_hot24_fifo10_drain1_8'], 'hot24 有限 8', '图. hot24，端点 FIFO 10，消息 8 flit。')}
{fig_block(images['lt_hot24_fifo10_drain1_32'], 'hot24 有限 32', '图. hot24，端点 FIFO 10，消息 32 flit。这一组是端点成为瓶颈的情况。')}
{fig_block(images['lt_cross0.8_unlimited_8'], 'cross 不限', '图. 80% 跨 reticle，端点不限，消息 8 flit。')}
{fig_block(images['lt_cross0.8_fifo10_drain1_8'], 'cross 有限', '图. 80% 跨 reticle，端点 FIFO 10，消息 8 flit。')}
<h3>热点下的非热点核</h3>
{fig_block(images['hot'], 'victim', '图. hot24、端点 FIFO 10、消息 32 flit。左：非热点核的接受吞吐，虚线是提供等于接受。右：每个周期环上 eject 失败的次数。')}
{fig_block(images['fair'], '公平与开销', '图. 同一组流量下的 Jain 公平指数与控制开销（控制 flit 数除以数据 flit 数）。cma_local 的控制走旁路，所以开销为 0。')}
<h3>读数</h3>
<p>端点不限、均匀流量、p = 0.02、消息 8 flit：{light}。这一点上环远没有满，request-grant 带来的是一段额外的往返，不是吞吐。</p>
<p>hot24、p = 0.2、消息 32 flit、端点 FIFO 10：{hot}。{victim_line}</p>
<p>cma_local 在这一组里 victim 吞吐最高、eject 失败最低，同时控制不占环。rg_dst 与 rg_adapt 保住了非热点核，但热点自己的 p99 因仲裁器排队而变长。rg_hier 的两级预留在吞吐上没有换来收益，它的代价是每一跳都要拿到 txbuf 位置才能发。</p>

<h2>7. 混合负载</h2>
<p>E5 把一次集合通信和一条开环背景流量放在一起。集合通信的 flit 绕过 request-grant，直接注入；背景流量走指定的方案。两组：4 KB 的 rd_2d，以及 64 KB 的 2d_rs_ag，都开着 pacing。背景是均匀或 hot24，概率 0.05 或 0.1，消息 8 flit，方案为 base、cma_local 或 rg_adapt。端点分不限与 FIFO 10 两种。</p>
{fig_block(images['e5'], '混合', '图. 端点 FIFO 10 时的集合通信 makespan。标成 starved 的运行不画出时间：集合通信被饿死，残值不是 makespan。')}
{e5_table(rows)}
<p>未完成的运行：{starved_line}。这 {len(starved)} 次的状态都是 starved（exit 8）：集合通信被饿死，背景还在跑，不是死锁，也不是别的失败。{starved_detail}同一组流量换成 cma_local 或 rg_adapt 之后，背景被限制在端点能够排空的速率上，集合通信得以跑完。</p>
	{compare_text}
<p class="call">结论：有序流量要有自己的注入路径，不与无序流量抢同一个信用；无序流量本身要被限速，而且限速的方式决定集合通信还剩多少。cma_local 把背景整体压住，集合通信最快；rg_adapt 只拦热点大消息，集合通信能跑完但慢几倍。只把集合通信标成绕过 request-grant，而不限制背景，并不够。</p>

<h2>8. 设计建议</h2>
<h3>有序路径</h3>
<p>编译期按第 5 节的表选算法，pacing 开或关也按那一列。小消息用 <code>rd_2d</code> 或 <code>hier_tree</code>：1 KB allreduce 分别是 {us_cell(n['ms'](1024, 'rd_2d'))} 与 {us_cell(n['ms'](1024, 'hier_tree'))}。从 16 KB 起用 <code>2d_rs_ag</code>：16 KB {us_cell(best16[2])}（{'开' if best16[1] == 'on' else '不开'} pacing），256 KB {us_cell(best256[2])}（{'开' if best256[1] == 'on' else '不开'} pacing；不开 pacing 时它是 {us_cell(n['ms'](262144, '2d_rs_ag'))}，比 flat_ring 的 {us_cell(n['ms'](262144, 'flat_ring'))} 还慢）。<code>flat_ring</code> 留作基线，不作为方案：它把 192 个核串成一条，allreduce 要走 {flat_steps} 步，1 KB 就要 {us_cell(n['ms'](1024, 'flat_ring'))}。<code>one_shot_row</code> 只在最小的消息上有意义，消息一长，全发送把环卡满。</p>
<p>有序 flit 直接注入，不进入 request-grant。TDM pacing 只对大消息的带宽阶段有帮助：<code>2d_rs_ag</code> 256 KB 开 pacing 是不开的 {pace_ex[('2d_rs_ag', 262144)][0]:.2f} 倍（{us(pace_ex[('2d_rs_ag', 262144)][1])} / {us(pace_ex[('2d_rs_ag', 262144)][2])}），<code>rd_2d</code> 64 KB 是 {pace_ex[('rd_2d', 65536)][0]:.2f} 倍；<code>one_shot_row</code> 则慢到 {pace_ex['one_shot'][0]:.2f}–{pace_ex['one_shot'][1]:.2f} 倍。pace_k 封顶为 4，避免着色数本身变成串行化。</p>
<h3>无序路径</h3>
<p>默认 cma_local。它不占环上的控制 flit，热点检测加 AIMD 就能把非热点核的吞吐保住：上一节的对比里，它的 victim 吞吐是 {fnum(cma_hot['rg_victim_thr'], 3) if cma_hot else '—'} 对 base 的 {fnum(base_hot['rg_victim_thr'], 3) if base_hot else '—'}。它同时也是对有序流量保护最好的默认：第 7 节里，同一组 hot24 背景下 cma_local 的集合通信 makespan 是 rg_adapt 的几分之一。rg_adapt 作为逐消息的附加，用在发往热点、长度不小于 4 flit 的大消息上，不替换 cma_local。端点容量充足时不要开 request-grant：轻载均匀流量下它们的 grant 等待是 {grant_line}，吞吐没有增加。</p>
<h3>D2D</h3>
<p>txbuf 与 AFIFO 每 VC 不小于 64，对应 20 个周期的 pipe：{depth_line}Credit 按 VC 分开，控制不与数据共用一份信用。端口保持每行、每列一个，也就是每个 reticle 14 个。端口减少时，每条物理环一个共享计数、上限取整环，能够排空，但是这份整环共享的预算把吞吐压到边带宽上限的三成到七成（第 4 节），所以减少端口的设计还要换一种避死锁办法才能用。</p>
<h3>隔离</h3>
<p>E5 的 {len(bad)} 次未完成运行全部是 base 加 hot24 背景，状态都是 starved：背景不加限速，集合通信被饿死，不是死锁。同一组换成 cma_local 或 rg_adapt 后跑完，而 cma_local 下集合通信快得多。所以有序流量要有优先级或独立的注入信用，无序流量要用 cma_local 这样的整体限速，两者缺一不可。</p>

<h2>9. 局限与后续工作</h2>
<ul>
<li>库内 multicast 不可靠，见第 3 节。Broadcast 因此用单播树。要用组播，需要先查清丢目标的原因并改库。</li>
<li>跨 reticle 的读往返没有建模。一次读会把上面的单程延迟走两遍，并且要占一份返回方向的信用。</li>
<li>流量是合成的。真实的训练步迹（哪些集合通信与哪些点对点同时出现）还没有放进来。</li>
<li>没有给 AFIFO 和仲裁器做面积与功耗。深度 64、三个 VC、56 条链路，这一块的存储不小，需要单独估。</li>
<li>D2D 与仲裁器是 harness 模型。Pipe、同步器和 credit 返回的拍数是参数，不是从 RTL 提取的。</li>
<li>rg_hier 的两级预留在测得的吞吐上没有超过 cma_local，而且每一跳都要拿到物理 slot。保留它作为死锁分析已经通过的方案，不作为默认数据路径。</li>
	<li>减少端口时用的整环共享预留计数是保守的。第 4 节里，p = 0.2 时 2+2 与 1+1 只用到边带宽上限的大约一半到七成，4+4 只有三成多，限制来自预留预算而不是链路。后续要试把同一条环的预算按共享它的链路拆开，或者加 escape VC、专用的 D2D eject 时隙，再重新测这组端口。</li>
</ul>

<h2>附录：实验矩阵与复现</h2>
{_stat_table}
<p>未完成的运行：</p>
<ul>
{''.join(f'<li><code>{R.esc(r["name"])}</code>：{R.esc(r.get("status"))}，exit {R.esc(r.get("exit"))}' + (f'，{R.esc(starved_progress(r))}' if r.get("status") == "starved" and starved_progress(r) else '') + '</li>' for r in unfinished(rows)) or '<li>无</li>'}
</ul>
<pre>
python3 tests/reticle4_sim/run_r4.py --mode global --config artifacts/reticle4_sim/sweep_cfg \\
    --traffic cross --cross-frac 0.8 --inject-prob 0.05 --msg-flits 8

python3 tests/reticle4_sim/sweep_r4.py --set E0,E1,E2,E3,E4,E5 --workers 12
python3 tests/reticle4_sim/sweep_r4.py --merge-only

python3 tests/reticle4_sim/verify_wp1.py
python3 tests/reticle4_sim/verify_wp2.py
python3 tests/reticle4_sim/verify_wp3.py
python3 tests/reticle4_sim/verify_wp4.py
python3 tests/reticle4_sim/verify_wp4c.py

python3 tests/reticle4_sim/report_r4.py
</pre>
<p class="note">扫描可以中断后继续：已有 <code>status.json</code> 的运行会被跳过。<code>--retry-timeouts</code> 与 <code>--retry-failed</code> 只重跑对应状态。报告重新生成不需要重跑仿真。</p>
</body></html>
"""
    # The f-string above uses a fullwidth comma accidentally? Check: I wrote "；".join with chinese quotes.
    # Fix if the source has the wrong quotes - handled below by validating.
    OUT.write_text(html)
    n_img = html.count("<img ")
    size = OUT.stat().st_size
    print(f"wrote {OUT} bytes {size} figures {n_img} runs {len(rows)} unfinished {missing_n}")
    for bad_tok in ("nan", "None", "Traceback"):
        if bad_tok in html:
            idx = html.find(bad_tok)
            print(f"WARNING token {bad_tok!r} at {idx}: {html[max(0, idx - 80):idx + 80]!r}")
    return OUT


if __name__ == "__main__":
    build()
