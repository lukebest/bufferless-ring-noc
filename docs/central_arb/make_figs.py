#!/usr/bin/env python3
"""Draw the central-arbitration figures from data.json into figs/."""
import json
import math
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

HERE = Path(__file__).resolve().parent
FIGS = HERE / "figs"
FIGS.mkdir(exist_ok=True)
D = json.loads((HERE / "data.json").read_text())

plt.rcParams["font.sans-serif"] = ["Noto Sans CJK SC", "DejaVu Sans"]
plt.rcParams["axes.unicode_minus"] = False

NAME = {"none": "无仲裁 (none)", "dbid": "DBID", "itag_age": "I-tag age",
        "ca_credit": "CA-Credit", "ca_gislip": "CA-GiSLIP", "ca_rate": "CA-Rate"}
COLOR = {"none": "#555555", "dbid": "#9467bd", "itag_age": "#8c564b",
         "ca_credit": "#1f77b4", "ca_gislip": "#d62728", "ca_rate": "#2ca02c"}
STYLE = {"none": "--", "dbid": ":", "itag_age": "-.", "ca_credit": "-", "ca_gislip": "-", "ca_rate": "-"}
OPS = (("read", "读"), ("write", "写"))


def pts(scheme, op):
    return D["main"].get(f"{scheme}/{op}", [])


def line_fig(name, ykey, ylabel, title, logy=False, xkey="offered"):
    fig, axes = plt.subplots(1, 2, figsize=(11.5, 4.2), sharey=False)
    for ax, (op, op_cn) in zip(axes, OPS):
        for s in D["schemes"]:
            p = [q for q in pts(s, op) if q.get(ykey) is not None]
            if not p:
                continue
            ax.plot([q[xkey] for q in p], [q[ykey] for q in p], STYLE[s], color=COLOR[s],
                    marker="o", ms=3.5, lw=1.6, label=NAME[s])
        ax.set_xlabel("注入负载 offered (B/ns)")
        ax.set_ylabel(ylabel)
        ax.set_title(f"{title} - {op_cn}")
        ax.axvline(D["link_cap"], color="#bbbbbb", lw=0.9)
        ax.grid(alpha=0.3)
        if logy:
            ax.set_yscale("log")
    axes[0].legend(fontsize=8)
    fig.tight_layout()
    fig.savefig(FIGS / name, dpi=140)
    plt.close(fig)


def gain_fig():
    fig, axes = plt.subplots(1, 2, figsize=(11.5, 4.0))
    schemes = [s for s in D["schemes"] if s != "none"]
    for ax, (key, title, pct) in zip(axes, (("peak_goodput", "峰值吞吐相对 none 的变化", True),
                                            ("knee_offered", "饱和注入负载 (goodput/offered≥0.97) 相对 none 的变化", True))):
        w = 0.38
        for i, (op, op_cn) in enumerate(OPS):
            base = D["summary"].get(f"none/{op}", {}).get(key) or 0
            vals = []
            for s in schemes:
                v = D["summary"].get(f"{s}/{op}", {}).get(key)
                vals.append((v / base - 1) * 100 if v is not None and base else 0)
            xs = [j + (i - 0.5) * w for j in range(len(schemes))]
            bars = ax.bar(xs, vals, w, label=op_cn, color=("#4c78a8", "#f58518")[i])
            for b, v in zip(bars, vals):
                ax.text(b.get_x() + b.get_width() / 2, v + (0.3 if v >= 0 else -0.3), f"{v:+.1f}%",
                        ha="center", va="bottom" if v >= 0 else "top", fontsize=7)
        ax.axhline(0, color="k", lw=0.8)
        ax.set_xticks(range(len(schemes)))
        ax.set_xticklabels([NAME[s] for s in schemes], fontsize=8)
        ax.set_title(title, fontsize=10)
        ax.set_ylabel("%")
        ax.grid(axis="y", alpha=0.3)
    axes[0].legend()
    fig.tight_layout()
    fig.savefig(FIGS / "gain.png", dpi=140)
    plt.close(fig)


def rtt_fig():
    if not D["rtt"]:
        return
    fig, axes = plt.subplots(2, 2, figsize=(11.5, 7))
    for col, (op, op_cn) in enumerate(OPS):
        for row, (key, yl) in enumerate((("goodput", "goodput (B/ns)"), ("lat", "平均延迟 (ns)"))):
            ax = axes[row][col]
            for s in ("ca_credit", "ca_gislip", "ca_rate"):
                rows = [r for r in D["rtt"] if r["scheme"] == s and r["op"] == op]
                base = [q for q in pts(s, op) if q["prob"] is not None and rows and abs(q["prob"] - rows[0]["prob"]) < 1e-9]
                xs = sorted({(r["rtt"], r[key]) for r in rows} | ({(50.0, base[0][key])} if base else set()))
                ax.plot([x for x, _ in xs], [y for _, y in xs], "o-", color=COLOR[s], label=NAME[s])
            nb = [q for q in pts("none", op) if rows and abs(q["prob"] - rows[0]["prob"]) < 1e-9]
            if nb:
                ax.axhline(nb[0][key], color=COLOR["none"], ls="--", label="无仲裁")
            ax.set_xscale("log")
            ax.set_xlabel("控制面往返 RTT (ns)")
            ax.set_ylabel(yl)
            ax.set_title(f"{op_cn}: {yl}")
            ax.grid(alpha=0.3)
    axes[0][0].legend(fontsize=8)
    fig.tight_layout()
    fig.savefig(FIGS / "rtt.png", dpi=140)
    plt.close(fig)


def area_fig():
    schemes = D["schemes"]
    fig, ax = plt.subplots(figsize=(9.5, 4.4))
    for i, s in enumerate(schemes):
        parts = D["area"].get(s, {}).get("parts", [])
        bottom = 0.0
        for j, p in enumerate(parts):
            v = p["bits"] / 1e5
            ax.bar(i, v, bottom=bottom, color=plt.cm.tab20(j % 20), edgecolor="white", lw=0.4)
            bottom += v
        ax.text(i, bottom + 0.005, f"{1 + bottom:.3f}", ha="center", fontsize=8)
    ax.set_xticks(range(len(schemes)))
    ax.set_xticklabels([NAME[s] for s in schemes], fontsize=8)
    ax.set_ylabel("额外面积 (1 + bits/1e5 中的 bits/1e5)")
    ax.set_title("各方案状态位折算面积 (每个色块是一项，明细见表)")
    ax.grid(axis="y", alpha=0.3)
    fig.tight_layout()
    fig.savefig(FIGS / "area.png", dpi=140)
    plt.close(fig)


def gmean(vals):
    vals = [v for v in vals if v and v > 0]
    return math.exp(sum(math.log(v) for v in vals) / len(vals)) if vals else 0.0


def frontier(points):
    """points: list of (area, perf, ...) maximise perf, minimise area."""
    out = []
    for p in points:
        if not any((q[0] <= p[0] and q[1] >= p[1]) and (q[0] < p[0] or q[1] > p[1]) for q in points):
            out.append(p)
    return sorted(out)


def pareto_points():
    base = {op: D["summary"].get(f"none/{op}", {}).get("peak_goodput") or 1.0 for op, _ in OPS}
    pts_ = []
    # baselines and central defaults: peak goodput over main loads, p99 at the pareto load
    pl = None
    for r in D["pareto"]:
        pl = r["prob"]
    for s in D["schemes"]:
        perf = gmean([(D["summary"].get(f"{s}/{op}", {}).get("peak_goodput") or 0) / base[op] for op, _ in OPS])
        p99 = []
        for op, _ in OPS:
            for q in pts(s, op):
                if pl is not None and abs(q["prob"] - pl) < 1e-9:
                    p99.append(q["p99"])
        pts_.append({"name": NAME[s], "scheme": s, "area": D["area"][s]["area"], "perf": perf,
                     "p99": gmean(p99), "kind": "main"})
    variants = {}
    for r in D["pareto"]:
        variants.setdefault(r["variant"], {})[r["op"]] = r
    for v, byop in variants.items():
        if len(byop) < 2:
            continue
        r0 = next(iter(byop.values()))
        perf = gmean([byop[op]["goodput"] / base[op] for op, _ in OPS])
        pts_.append({"name": v, "scheme": r0["scheme"], "area": r0["area"], "perf": perf,
                     "p99": gmean([byop[op]["p99"] for op, _ in OPS]), "kind": "variant"})
    return pts_


def pareto_fig():
    P = pareto_points()
    D["_pareto_points"] = P
    fig, axes = plt.subplots(1, 2, figsize=(12.5, 4.8))
    for ax, key, yl, better in ((axes[0], "perf", "几何平均归一化峰值吞吐 (无仲裁=1)", "max"),
                                (axes[1], "p99", "p99 延迟 (ns, 读写几何平均, 过载点)", "min")):
        offs = [(4, 4), (4, -9), (-40, 5), (6, 12), (-30, -10), (8, -3)]
        for n_, p in enumerate(sorted(P, key=lambda x: (x["area"], x[key]))):
            ax.scatter(p["area"], p[key], s=60 if p["kind"] == "main" else 34,
                       color=COLOR[p["scheme"]], marker="o" if p["kind"] == "main" else "^",
                       edgecolor="k", lw=0.6, zorder=3)
            ax.annotate(p["name"], (p["area"], p[key]), fontsize=6.5, xytext=offs[n_ % len(offs)],
                        textcoords="offset points")
        sign = 1 if better == "max" else -1
        fr = frontier([(p["area"], sign * p[key]) for p in P if p[key]])
        if fr:
            ax.plot([f[0] for f in fr], [sign * f[1] for f in fr], "-", color="#999999", lw=1.2, zorder=1)
        ax.set_xlabel("面积代理 = 1 + 状态位/1e5")
        ax.set_ylabel(yl)
        ax.grid(alpha=0.3)
    axes[0].set_title("性能 - 面积 Pareto (越靠左上越好)")
    axes[1].set_title("尾延迟 - 面积 (越靠左下越好)")
    fig.tight_layout()
    fig.savefig(FIGS / "pareto.png", dpi=140)
    plt.close(fig)
    (HERE / "pareto_points.json").write_text(json.dumps(P, indent=1))


def main():
    line_fig("goodput.png", "goodput", "goodput (B/ns)", "吞吐")
    line_fig("lat_avg.png", "lat", "平均延迟 (ns)", "平均延迟", logy=True)
    line_fig("lat_p99.png", "p99", "p99 延迟 (ns)", "p99 延迟", logy=True)
    gain_fig()
    rtt_fig()
    area_fig()
    pareto_fig()
    print("figures in", FIGS)


if __name__ == "__main__":
    main()
