#!/usr/bin/env python3
"""Collect dstwin sweeps against the off / srcfc baselines into data.json and figures."""
import csv
import json
import sys
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
sys.path.insert(0, str(REPO / "tests/soc_sim"))
from makespan_report import AREA_DENOM, pareto4_components  # noqa: E402

plt.rcParams["font.sans-serif"] = ["Noto Sans CJK SC", "DejaVu Sans"]
plt.rcParams["axes.unicode_minus"] = False

SCENES = ("uniform_read", "uniform_write", "hotspot_read", "hotspot_write")
LABEL = {"uniform_read": "均匀读", "uniform_write": "均匀写", "hotspot_read": "hotspot 读", "hotspot_write": "hotspot 写"}
BASELINE = REPO / "out/noc_pareto4"
# Recommended config per scene as an effective key; the write window is 0, so write scenes equal off.
REC_KEY = {"uniform_read": "off_dwp12", "uniform_write": "off", "hotspot_read": "off_dwp12", "hotspot_write": "off"}
SWEEPS = [REPO / "out/noc_dstwin", REPO / "out/noc_dstwin2", REPO / "out/noc_dstwin3"]
TOTAL_BYTES = 46080 * 512
BOUND_NS = {"uniform_read": TOTAL_BYTES / 7680, "uniform_write": TOTAL_BYTES / 7680,
            "hotspot_read": TOTAL_BYTES / 1707, "hotspot_write": TOTAL_BYTES / 1707}


def load(run):
    s = run / "C" / "summary.json"
    if not s.exists():
        return None
    j = json.loads(s.read_text())
    out = run / "C" / "out"
    tr = j.get("traffic") or {}
    if j.get("abort_note") or tr.get("done") != tr.get("expected_txns"):
        return None
    ph = list(csv.DictReader(open(out / "phase_summary.csv")))[0]
    cores = sorted(float(r["makespan_ns"]) for r in csv.DictReader(open(out / "group_summary.csv")))
    series, prev_b, prev_t = [], 0, 0.0
    for r in csv.DictReader(open(out / "cycles.csv")):
        t, b = int(r["cycle"]) * 0.2, int(r["bytes"])
        if t > prev_t:
            series.append((t, (b - prev_b) / (t - prev_t)))
        prev_b, prev_t = b, t
    return {"makespan": float(ph["makespan_ns"]), "cores": cores, "series": series,
            "dst_win_read": j.get("dst_win_read", 0), "dst_win_write": j.get("dst_win_write", 0),
            "dst_win_port": j.get("dst_win_port", 0) or 0,
            "cc_scheme": j.get("cc_scheme")}


def area(scheme, wr=0, ww=0):
    meta = {"scheme": scheme, "dst_win_read": wr, "dst_win_write": ww}
    return 1 + sum(v for _, v in pareto4_components(meta, dict(meta))) / AREA_DENOM


def eff_key(scene, r):
    base = "srcfc" if r["cc_scheme"] == "srcfc" else "off"
    w = r["dst_win_read" if scene.endswith("read") else "dst_win_write"] or 0
    return base if w == 0 else f"{base}_dw{'p' if r['dst_win_port'] else ''}{w}"


def robust(runs0):
    """runs0: {scene: [loaded seed-0 runs]}; returns {scene: {key: stats}} over seed 0 + noc_robust* runs."""
    samples = {}

    def add(scene, r, seed, name):
        d = samples.setdefault((scene, eff_key(scene, r)), {})
        if seed in d and abs(d[seed] - r["makespan"]) > 1e-6:
            print(f"WARN {scene} {eff_key(scene, r)} s{seed}: makespan {d[seed]} != {r['makespan']} ({name})")
        d.setdefault(seed, r["makespan"])

    for scene in SCENES:
        for r in runs0[scene]:
            add(scene, r, 0, "seed0")
        for root in sorted((REPO / "out").glob("noc_robust*")):
            for d in sorted(root.glob(f"{scene}_*_s*")):
                seed = d.name.rsplit("_s", 1)[1]
                r = load(d) if d.is_dir() and seed.isdigit() else None
                if r:
                    # inject_seed 1 is the hotspot baseline, which is labelled seed 0.
                    s = 0 if scene.startswith("hotspot") and int(seed) == 1 else int(seed)
                    add(scene, r, s, d.name)
    out = {}
    for (scene, key), d in sorted(samples.items()):
        sf = samples.get((scene, "srcfc"), {})
        seeds = sorted(d)
        com = [s for s in seeds if s in sf]
        v = list(d.values())
        row = {"n": len(v), "seeds": seeds, "mean": sum(v) / len(v), "min": min(v), "max": max(v),
               "mean_vs_srcfc_pct": None, "paired_n": len(com), "worst_vs_srcfc_pct": None, "best_vs_srcfc_pct": None}
        if com:
            row["mean_vs_srcfc_pct"] = (sum(d[s] for s in com) / sum(sf[s] for s in com) - 1) * 100
            deltas = [(d[s] / sf[s] - 1) * 100 for s in com]
            row["worst_vs_srcfc_pct"], row["best_vs_srcfc_pct"] = max(deltas), min(deltas)
        out.setdefault(scene, {})[key] = row
    return out


def robust_fig(rb):
    fig, axes = plt.subplots(2, 2, figsize=(12, 7))
    for ax, scene in zip(axes.flat, SCENES):
        rows = rb.get(scene, {})
        keys = [k for k in ("off", "srcfc") if k in rows and rows[k]["paired_n"]]
        keys += sorted((k for k in rows if k.startswith("off_dw") and rows[k]["n"] >= 2 and rows[k]["paired_n"]),
                       key=lambda k: (k.startswith("off_dwp"), int(k.lstrip("ofsrc_dwp"))))
        rw = "读" if scene.endswith("read") else "写"

        def label(k):
            if not k.startswith("off_dw"):
                return k
            return f"{'按端口' if k.startswith('off_dwp') else '整核'}\n{rw}W={k.lstrip('ofsrc_dwp')}"

        for i, k in enumerate(keys):
            r = rows[k]
            m = r["mean_vs_srcfc_pct"]
            rec = k == REC_KEY[scene] and k != "off"
            color = "tab:gray" if k == "off" else "k" if k == "srcfc" else "tab:green" if rec else \
                "tab:orange" if k.startswith("off_dwp") else "tab:blue"
            ax.bar(i, m, color=color, alpha=.8,
                   yerr=[[m - r["best_vs_srcfc_pct"]], [r["worst_vs_srcfc_pct"] - m]], capsize=3)
        ax.set_xticks(range(len(keys)), [f"{label(k)}\nn={rows[k]['paired_n']}" for k in keys], fontsize=7)
        ax.margins(y=.15)
        ax.axhline(0, color="k", lw=1)
        ax.set_title(f"{LABEL[scene]}：多种子鲁棒性")
        ax.set_ylabel("% 相对 srcfc（配对均值）")
        ax.grid(alpha=.3, axis="y")
    fig.suptitle("绿：推荐配置（按端口阻塞，读 W=12）；橙：按端口阻塞；蓝：整核阻塞；灰：off。误差棒为单种子最好与最差。", fontsize=9)
    fig.tight_layout()
    fig.savefig(HERE / "figs/robust_bars.png", dpi=150)


def main():
    data = {"scenes": {}, "bound_ns": BOUND_NS}
    runs0 = {}
    for scene in SCENES:
        runs = {"off": load(BASELINE / f"{scene}_off"), "srcfc": load(BASELINE / f"{scene}_srcfc")}
        for root in SWEEPS:
            for d in sorted(root.glob(f"{scene}_*_dw*")):
                r = load(d)
                if r:
                    runs[d.name[len(scene) + 1:]] = r
        data["scenes"][scene] = {k: {kk: v[kk] for kk in ("makespan", "dst_win_read", "dst_win_write")}
                                 | {"core_min": v["cores"][0], "core_p50": v["cores"][len(v["cores"]) // 2],
                                    "core_max": v["cores"][-1]} for k, v in runs.items()}
        data["scenes"][scene]["_runs"] = runs
        runs0[scene] = [v for v in runs.values()]
    (HERE / "figs").mkdir(exist_ok=True)

    fig, axes = plt.subplots(2, 2, figsize=(12, 7))
    for ax, scene in zip(axes.flat, SCENES):
        sc = data["scenes"][scene]
        sf = sc["srcfc"]["makespan"]
        for base, mark in (("off", "o"), ("srcfc", "s")):
            pts = sorted((v["dst_win_read"] or v["dst_win_write"], v["makespan"]) for k, v in sc.items()
                         if k.startswith(f"{base}_dw"))
            if pts:
                ax.plot([p[0] for p in pts], [(p[1] / sf - 1) * 100 for p in pts], marker=mark, label=f"{base} + dstwin")
        ax.axhline(0, color="k", lw=1, label="srcfc")
        ax.axhline((sc["off"]["makespan"] / sf - 1) * 100, color="gray", ls="--", lw=1, label="off")
        ax.axhline((BOUND_NS[scene] / sf - 1) * 100, color="tab:red", ls=":", lw=1, label="理论下限")
        ax.set_xscale("log", base=2)
        ax.set_title(f"{LABEL[scene]}：makespan 相对 srcfc")
        ax.set_xlabel("每链路窗口 W")
        ax.set_ylabel("%")
        ax.set_ylim(max(-60, ax.get_ylim()[0]), min(40, ax.get_ylim()[1]))
        ax.grid(alpha=.3)
        ax.legend(fontsize=8)
    fig.tight_layout()
    fig.savefig(HERE / "figs/makespan_vs_w.png", dpi=150)

    pick = json.loads((HERE / "pick.json").read_text()) if (HERE / "pick.json").exists() else {}
    fig, axes = plt.subplots(2, 2, figsize=(12, 7))
    for ax, scene in zip(axes.flat, SCENES):
        runs = dict(data["scenes"][scene]["_runs"])
        if pick.get(scene) and (REPO / pick[scene]).is_dir():
            runs["推荐"] = load(REPO / pick[scene])
            pick_key = "推荐"
        else:
            pick_key = pick.get(scene)
        for key in ("off", "srcfc", pick_key):
            if key and runs.get(key):
                s = runs[key]["series"]
                ax.plot([t for t, _ in s], [v for _, v in s], label=f"{key}（{runs[key]['makespan']:.0f} ns）")
        cap = 7680 if scene.startswith("uniform") else 1707
        ax.axhline(cap, color="tab:red", ls=":", lw=1, label=f"下限对应的平均吞吐 {cap} B/ns")
        ax.set_title(f"{LABEL[scene]}：完成吞吐随时间（400 ns 窗口）")
        ax.set_xlabel("时间 (ns)")
        ax.set_ylabel("B/ns")
        ax.grid(alpha=.3)
        ax.legend(fontsize=8)
    fig.tight_layout()
    fig.savefig(HERE / "figs/throughput_series.png", dpi=150)

    for scene in SCENES:
        data["scenes"][scene].pop("_runs")
    data["area"] = {"off": 1.0, "srcfc": area("srcfc")}
    for w in (2, 4, 8, 12, 16, 32):
        data["area"][f"off_dw{w}"] = area(f"off_dw{w}", w, w)
        data["area"][f"srcfc_dw{w}"] = area(f"srcfc_dw{w}", w, w)
    for w in (8, 10, 12):
        data["area"][f"off_dr{w}"] = area(f"off_dw{w}", w, 0)
    data["area"]["recommended"] = area("off_dwp12", 12, 0)
    data["pick"] = pick
    data["robust"] = robust(runs0)
    robust_fig(data["robust"])
    data["recommended"] = {"config": "base off, --dst-win-read 12 --dst-win-write 0 --dst-win-port 1",
                           "area": data["area"]["recommended"],
                           "scenes": {s: {"key": k, "off": data["robust"][s]["off"], "srcfc": data["robust"][s]["srcfc"],
                                          "rec": data["robust"][s][k]} for s, k in REC_KEY.items()}}
    (HERE / "data.json").write_text(json.dumps(data, indent=1, ensure_ascii=False))
    for scene in SCENES:
        sc = data["scenes"][scene]
        sf = sc["srcfc"]["makespan"]
        print(f"{LABEL[scene]:10} bound {BOUND_NS[scene]:7.0f}", " ".join(
            f"{k}:{v['makespan']:.0f}({(v['makespan'] / sf - 1) * 100:+.1f}%)" for k, v in sorted(sc.items(), key=lambda x: x[1]["makespan"])))
    print(json.dumps(data["area"]))
    for scene in SCENES:
        print(f"[robust] {LABEL[scene]}")
        for k, r in sorted(data["robust"].get(scene, {}).items(), key=lambda x: x[1]["mean"]):
            pct = lambda x: "   n/a" if x is None else f"{x:+6.2f}"
            print(f"  {k:12} n={r['n']} mean={r['mean']:8.0f} min={r['min']:8.0f} max={r['max']:8.0f} "
                  f"vs_srcfc={pct(r['mean_vs_srcfc_pct'])}% worst={pct(r['worst_vs_srcfc_pct'])}% paired_n={r['paired_n']}")


if __name__ == "__main__":
    main()
