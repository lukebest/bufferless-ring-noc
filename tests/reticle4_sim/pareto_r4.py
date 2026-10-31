#!/usr/bin/env python3
"""Makespan versus control area for the 4-reticle request-grant schemes.

Each run directory under artifacts/reticle4_sim/wp5/runs holds the simulator's
args.json, status.json, and rg.json. The design point comes from the args, not
from the directory name: the scheme plus the knobs area_r4.area() prices.
A workload cell is the traffic that point was measured on.

Per arrival class (batch, and poisson at each offered rate) the metric is the
geometric mean, over cells where both this point and base exited 0, of
makespan / base makespan in the same cell. A point that failed any cell is
drawn hollow and annotated with the failure count.
"""
import argparse
import json
import math
import sys
from collections import defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
sys.path.insert(0, str(HERE))
import area_r4  # noqa: E402

RUNS = REPO / "artifacts/reticle4_sim/wp5/runs"

# Knobs area_r4.area_lda accepts, and the CLI flag a future sweep will pass.
LDA_FLAGS = {
    "org": "--rg-lda-org",
    "q": "--rg-lda-q",
    "p": "--rg-lda-p",
    "wl": "--rg-lda-wl",
    "ws": "--rg-lda-ws",
    "pri": "--rg-lda-pri",
    "pbits": "--rg-lda-pbits",
    "report": "--rg-lda-report",
    "route": "--rg-lda-route",
}
LDA_DEFAULTS = {
    "org": area_r4.LDA_ORG, "q": area_r4.LDA_Q, "p": area_r4.LDA_P,
    "wl": area_r4.LDA_WL, "ws": area_r4.LDA_WS, "pri": area_r4.LDA_PRI,
    "pbits": area_r4.LDA_PBITS, "report": area_r4.LDA_REPORT, "route": area_r4.LDA_ROUTE,
}
LDA_INT = {"q", "p", "wl", "ws", "pbits", "report"}

SURFACE = "#fcfcfb"
INK = "#0b0b0b"
INK_MUTED = "#52514e"
GRID = "#e4e3de"
FRONTIER = "#0b0b0b"

# Categorical hues, light mode of the dataviz reference palette, first three slots:
# the largest prefix that passes the all-pairs check. Past that, identity is a
# marker, not another hue. Org uses the first two slots; priority is a marker.
BLUE = "#2a78d6"
ORANGE = "#eb6834"
AQUA = "#1baf7a"
ORG_COLOR = {"reticle": BLUE, "central": ORANGE}
PRI_MARKER = {"fifo": "s", "ldf": "D", "": "o"}
NAMED_STYLE = {
    "base": (INK, "o"),
    "rg_dst": (AQUA, "o"),
    "rg_spec": (AQUA, "s"),
    "cma_local": (AQUA, "^"),
    "rg_hier": (AQUA, "v"),
    "rg_adapt": (AQUA, "P"),
    "base_random": (INK_MUTED, "o"),
    "base_rotate": (INK_MUTED, "s"),
    "base_open": (INK_MUTED, "^"),
    "base_open_random": (INK_MUTED, "v"),
    "rg_lrf": (ORANGE, "D"),
}


def flag_map(sim_args):
    """Positional values of a flat argv list, flags without a value included."""
    out = {}
    args = [str(a) for a in sim_args]
    i = 0
    while i < len(args):
        a = args[i]
        if a.startswith("--") and i + 1 < len(args) and not args[i + 1].startswith("--"):
            out[a] = args[i + 1]
            i += 2
        else:
            out[a] = True
            i += 1
    return out


def _endpoint(flags):
    """Same naming as sweep_wp5: unlimited unless the endpoint FIFO is limited."""
    if "--ep-rx-fifo" not in flags and "--ep-drain" not in flags:
        return "unlimited"
    fifo = flags.get("--ep-rx-fifo", "0")
    drain = flags.get("--ep-drain", "0")
    return f"fifo{fifo}_drain{drain}"


def design_of(flags):
    """Scheme plus the knobs area_r4.area() takes. Missing lda knobs are its defaults."""
    scheme = flags.get("--rg-scheme", "none")
    knobs = {}
    if scheme == "base":  # no-request-grant controls: serving order and source window depth
        name = "base"
        if flags.get("--rg-open", "16") != "16":
            name += "_open"
        if flags.get("--core-order", "fixed") != "fixed":
            name += "_" + flags["--core-order"]
        return name, {}
    if scheme == "rg_lrf":
        for flag, raw in flags.items():
            if flag.startswith("--rg-lrf-"):
                key = flag[len("--rg-lrf-"):].replace("-", "_")
                knobs[key] = raw if key == "scope" else int(raw)
        return scheme, knobs
    if scheme == "rg_lda":
        knobs = dict(LDA_DEFAULTS)
        for key, flag in LDA_FLAGS.items():
            if flag in flags:
                raw = flags[flag]
                knobs[key] = int(raw) if key in LDA_INT else raw
    return scheme, knobs


def point_key(scheme, knobs):
    if not knobs:
        return scheme
    body = ",".join(f"{k}={knobs[k]}" for k in sorted(knobs))
    return f"{scheme}[{body}]"


def point_label(scheme, knobs):
    if scheme == "rg_lrf":
        return "lrf " + " ".join(f"{k}{v}" for k, v in sorted(knobs.items())) if knobs else "lrf"
    if scheme != "rg_lda":
        return scheme
    org = knobs.get("org", LDA_DEFAULTS["org"])
    pri = knobs.get("pri", LDA_DEFAULTS["pri"])
    return f"lda {org[0]} q{knobs.get('q', LDA_DEFAULTS['q'])} {pri}"


def cell_of(flags):
    """The workload a run measured. Two runs share a cell only when these match."""
    arrival = flags.get("--wl-arrival", "batch")
    rate = float(flags["--wl-rate"]) if arrival == "poisson" and "--wl-rate" in flags else None
    return (
        flags.get("--wl-dst", "uniform"),
        float(flags.get("--cross-frac", "0")),
        _endpoint(flags),
        arrival,
        rate,
        int(flags.get("--wl-msgs", "0")),
        int(flags.get("--inject-seed", "0")),
    )


def _load(path):
    try:
        return json.loads(path.read_text())
    except (OSError, json.JSONDecodeError):
        return None


def load_runs(root):
    """One record per run directory that has args.json. Exit comes from status.json."""
    runs = []
    if not root.is_dir():
        return runs
    for rd in sorted(p for p in root.iterdir() if p.is_dir()):
        spec = _load(rd / "args.json")
        if not spec or "sim_args" not in spec:
            continue
        flags = flag_map(spec["sim_args"])
        # A directory without status.json is still being written by the sweep.
        # It is not a result: only a finished run, exit 0 or not, is scored.
        if not (rd / "status.json").exists():
            continue
        status = _load(rd / "status.json") or {}
        exit_code = status.get("exit")
        rg = _load(rd / "rg.json") or {}
        workload = rg.get("workload") or {}
        makespan = workload.get("makespan_ns")
        scheme, knobs = design_of(flags)
        runs.append({
            "dir": rd.name,
            "scheme": scheme,
            "knobs": knobs,
            "key": point_key(scheme, knobs),
            "label": point_label(scheme, knobs),
            "cell": cell_of(flags),
            "exit": exit_code,
            "ok": exit_code == 0 and makespan is not None,
            "makespan_ns": makespan,
        })
    return runs


def arrival_class(cell):
    """batch is one class. Each poisson rate is its own, so rates are not pooled."""
    arrival, rate = cell[3], cell[4]
    if arrival == "poisson":
        return f"poisson {rate:g}" if rate is not None else "poisson"
    return arrival


def geomean(values):
    logs = [math.log(v) for v in values if v > 0]
    if not logs:
        return None
    return math.exp(sum(logs) / len(logs))


def metrics(runs, want_arrival=None, want_rate=None):
    """Normalized makespan per design point and arrival class, against base."""
    kept = []
    for r in runs:
        if want_arrival and r["cell"][3] != want_arrival:
            continue
        if want_rate is not None and r["cell"][4] != want_rate:
            continue
        kept.append(r)

    base = {}
    for r in kept:
        if r["scheme"] == "base" and r["ok"] and r["makespan_ns"]:
            base[(arrival_class(r["cell"]), r["cell"])] = r["makespan_ns"]

    grouped = defaultdict(list)
    for r in kept:
        grouped[(r["key"], arrival_class(r["cell"]))].append(r)

    points = []
    for (key, cls), rows in sorted(grouped.items()):
        scheme, knobs = rows[0]["scheme"], rows[0]["knobs"]
        area = area_r4.area(scheme, **knobs) if scheme in ("base", "rg_dst", "rg_spec", "cma_local", "rg_lda", "rg_lrf") \
            else area_r4.area("base_open") if scheme.startswith("base_open") \
            else area_r4.area("base") if scheme.startswith("base_") else None
        used, failed = [], 0
        for r in rows:
            if not r["ok"]:
                failed += 1
                continue
            b = base.get((cls, r["cell"]))
            if b:
                used.append(r["makespan_ns"] / b)
        points.append({
            "key": key,
            "scheme": scheme,
            "knobs": knobs,
            "label": rows[0]["label"],
            "arrival_class": cls,
            "area_ge": None if area is None else area["ge"],
            "area_mm2": None if area is None else area["mm2"],
            "norm_makespan": geomean(used),
            "cells_used": len(used),
            "cells_failed": failed,
            "cells_seen": len(rows),
        })
    return points


def frontier(points):
    """Pareto set: nothing else has both lower area and lower makespan. Ties stay."""
    ok = [p for p in points if p["norm_makespan"] is not None and p["area_mm2"] is not None]
    front = []
    for p in ok:
        dominated = any(
            o is not p and o["area_mm2"] <= p["area_mm2"] and o["norm_makespan"] <= p["norm_makespan"]
            and (o["area_mm2"] < p["area_mm2"] or o["norm_makespan"] < p["norm_makespan"])
            for o in ok
        )
        p["frontier"] = not dominated
        if p["frontier"]:
            front.append(p)
    for p in points:
        p.setdefault("frontier", False)
    front.sort(key=lambda p: (p["area_mm2"], p["norm_makespan"]))
    return front


def _style(p):
    scheme = p["scheme"]
    if scheme == "rg_lda":
        org = p["knobs"].get("org", "reticle")
        pri = p["knobs"].get("pri", "ldf")
        return ORG_COLOR.get(org, BLUE), PRI_MARKER.get(pri, "o")
    return NAMED_STYLE.get(scheme, (INK_MUTED, "o"))


def plot(points, path):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    classes = []
    for p in points:
        if p["arrival_class"] not in classes:
            classes.append(p["arrival_class"])
    n = max(1, len(classes))
    fig_w = max(6.4, 5.6 * n)
    fig, axes = plt.subplots(1, n, figsize=(fig_w, 5.2), squeeze=False, layout="constrained")
    fig.patch.set_facecolor(SURFACE)

    seen = set()
    for ax, cls in zip(axes[0], classes):
        ax.set_facecolor(SURFACE)
        rows = [p for p in points if p["arrival_class"] == cls and p["area_mm2"] is not None]
        front = frontier(rows)
        if len(front) >= 2:
            xs = [p["area_mm2"] for p in front]
            ys = [p["norm_makespan"] for p in front]
            ax.step(xs, ys, where="post", color=FRONTIER, linewidth=1.25, zorder=2)
        elif len(front) == 1:
            ax.scatter(
                [front[0]["area_mm2"]], [front[0]["norm_makespan"]],
                s=130, facecolor="none", edgecolor=FRONTIER, linewidths=1.1, zorder=2,
            )

        for p in rows:
            if p["norm_makespan"] is None:
                continue
            color, marker = _style(p)
            hollow = p["cells_failed"] > 0
            ax.scatter(
                [p["area_mm2"]], [p["norm_makespan"]],
                s=46, marker=marker, zorder=3,
                facecolor=SURFACE if hollow else color,
                edgecolor=color, linewidths=1.25,
            )
            if p["scheme"] != "rg_lda" and (p["scheme"] != "rg_lrf" or p["frontier"]):
                # Zero sits on the left spine of a symlog axis, so its label
                # goes right; every other label goes left, clear of the marker.
                dx = 11 if p["area_mm2"] == 0 else -11
                ax.annotate(
                    p["label"], (p["area_mm2"], p["norm_makespan"]),
                    textcoords="offset points", xytext=(dx, 9),
                    fontsize=8, color=INK, ha="left" if dx > 0 else "right",
                )
            if hollow:
                ax.annotate(
                    f"{p['cells_failed']} fail", (p["area_mm2"], p["norm_makespan"]),
                    textcoords="offset points", xytext=(6, -11), fontsize=7, color=INK_MUTED,
                )
            seen.add((p["scheme"], p["knobs"].get("org", ""), p["knobs"].get("pri", "")))

        vals = [p["norm_makespan"] for p in rows if p["norm_makespan"] is not None]
        if vals:
            lo, hi = min(vals), max(vals)
            # A span under about 5% is the noise around base = 1; show the
            # headroom a later point would need rather than zooming into it.
            if hi - lo < 0.05:
                lo, hi = min(lo, 0.9), max(hi, 1.1)
            pad = 0.08 * (hi - lo)
            ax.set_ylim(lo - pad, hi + pad)

        ax.set_xscale("symlog", linthresh=0.01)
        ax.set_xlabel("extra control area (mm²)", fontsize=10, color=INK)
        ax.set_ylabel("makespan / base", fontsize=10, color=INK)
        ax.set_title(cls, fontsize=12, color=INK, loc="left")
        ax.axhline(1.0, color=GRID, linewidth=0.8, zorder=1)
        ax.grid(True, color=GRID, linewidth=0.6)
        ax.tick_params(colors=INK_MUTED, labelsize=8)
        for spine in ax.spines.values():
            spine.set_color("#d5d4cf")

    handles = [
        plt.Line2D([0], [0], marker=m, linestyle="", markersize=7, markerfacecolor=c, markeredgecolor=c, label=name)
        for name, (c, m) in NAMED_STYLE.items() if any(s == name for s, _, _ in seen)
    ]
    for org, color in ORG_COLOR.items():
        if any(s == "rg_lda" and o == org for s, o, _ in seen):
            handles.append(plt.Line2D([0], [0], marker="o", linestyle="", markersize=7,
                                       markerfacecolor=color, markeredgecolor=color, label=f"rg_lda {org}"))
    for pri, marker in PRI_MARKER.items():
        if pri and any(s == "rg_lda" and p == pri for s, _, p in seen):
            handles.append(plt.Line2D([0], [0], marker=marker, linestyle="", markersize=7,
                                       markerfacecolor=SURFACE, markeredgecolor=INK, label=f"pri {pri}"))
    if any(p["frontier"] for p in points):
        handles.append(plt.Line2D([0], [0], marker="o", linestyle="", markersize=9,
                                   markerfacecolor="none", markeredgecolor=FRONTIER, label="Pareto frontier"))
    if any(p["cells_failed"] for p in points):
        handles.append(plt.Line2D([0], [0], marker="o", linestyle="", markersize=7,
                                   markerfacecolor=SURFACE, markeredgecolor=INK_MUTED, label="has failed cells"))
    if handles:
        fig.legend(handles=handles, frameon=False, fontsize=8, loc="outside right upper")

    fig.suptitle("Request-grant control: makespan versus area", fontsize=13, color=INK, x=0.0, ha="left")
    path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(path, dpi=140)
    plt.close(fig)


def _print(points):
    header = f"{'point':<28} {'class':<14} {'mm2':>8} {'makespan/base':>14} {'cells':>6} {'fail':>5}"
    print(header)
    print("-" * len(header))
    for p in points:
        mm2 = "-" if p["area_mm2"] is None else f"{p['area_mm2']:.4f}"
        norm = "-" if p["norm_makespan"] is None else f"{p['norm_makespan']:.3f}"
        star = " *" if p["frontier"] and p["norm_makespan"] is not None else ""
        print(f"{p['label']:<28} {p['arrival_class']:<14} {mm2:>8} {norm:>14} {p['cells_used']:6d} {p['cells_failed']:5d}{star}")
    priced = [p for p in points if p["area_mm2"] is not None]
    print(f"{len(points)} points, {len(priced)} with an area model; * marks the Pareto frontier")
    missing = sorted({p["scheme"] for p in points if p["area_mm2"] is None})
    if missing:
        print(f"no area model, plotted only in the table: {', '.join(missing)}")


def main():
    parser = argparse.ArgumentParser(description="Makespan versus area for the 4-reticle schemes")
    parser.add_argument("--runs", type=Path, nargs="+", default=[RUNS])
    parser.add_argument("--output", type=Path, default=REPO / "artifacts/reticle4_sim/wp5/pareto.json")
    parser.add_argument("--plot", type=Path, default=REPO / "artifacts/reticle4_sim/wp5/pareto.png")
    parser.add_argument("--arrival", default=None, help="keep one arrival class, e.g. batch or poisson")
    parser.add_argument("--rate", type=float, default=None, help="keep one poisson --wl-rate")
    args = parser.parse_args()

    runs = [r for root in args.runs for r in load_runs(root)]
    points = metrics(runs, args.arrival, args.rate)
    by_class = defaultdict(list)
    for p in points:
        by_class[p["arrival_class"]].append(p)
    for cls in by_class:
        frontier(by_class[cls])
    _print(points)

    payload = {
        "runs_scanned": len(runs),
        "filter": {"arrival": args.arrival, "rate": args.rate},
        "points": points,
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(payload, indent=2) + "\n")
    print(f"wrote {args.output}")
    if points:
        plot(points, args.plot)
        print(f"wrote {args.plot}")
    else:
        print("no runs matched; no plot")
    return 0


if __name__ == "__main__":
    sys.exit(main())
