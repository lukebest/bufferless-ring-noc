#!/usr/bin/env python3
"""Aggregate an lw screen (run_soc.py --batch-lw) into lw_screen.json and print the tables.

  python3 docs/srcfc_ca_model/make_lw_screen.py [RUN_DIR ...]

Default RUN_DIR: out/lw_screen_v1 (later dirs are merged; later dir wins on a name clash).
Run dir layout: <run_dir>/<scene>_<config>[_s<seed>]/C/{summary.json,out/group_summary.csv,out/phase_summary.csv}
Metrics (group = core rank; B/ns = bytes / (last_done_ns - first_issue_ns)):
  e1  core 0 throughput (one core, one 3DIO link; link peak 80 B/ns)
  e2  die throughput = all bytes / phase makespan (10 cores of one die, uniform; 8 links = 640 B/ns)
      plus the slowest and fastest core; e2l = the same with txns_per_pair 4
  e3  core 0 throughput on the cold link under hotspot background, and the background makespan
      = max last_done - min first_issue over the other 119 cores
A run counts only if summary.json has no abort_note and traffic.done == traffic.expected_txns.
"""
import csv
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
SCENES = ["e1", "e2", "e2l", "e3"]
LW_STATS = ["retry", "grant", "inflight_max", "pool_max", "pool_over", "wait_max", "cong_samples", "samples",
            "w_mean_upd", "floor_sent", "borrow_sent", "early_grants"]


def bw(row):
    span = float(row["last_done_ns"]) - float(row["first_issue_ns"])
    return int(row["bytes"]) / span if span > 0 else None


def load_run(d):
    sj = d / "C" / "summary.json"
    if not sj.exists():
        return None
    j = json.loads(sj.read_text())
    tr = j.get("traffic") or {}
    out = {"done": tr.get("done"), "expected": tr.get("expected_txns"), "abort": j.get("abort_note") or "",
           "lw": {k: (j.get("lw") or {}).get(k) for k in LW_STATS} if j.get("lw") else {},
           "dstwin_blocked": j.get("dstwin_blocked")}
    out["complete"] = (not out["abort"]) and out["done"] is not None and out["done"] == out["expected"]
    groups = {int(r["group"]): r for r in csv.DictReader(open(d / "C" / "out" / "group_summary.csv"))}
    phase = next(csv.DictReader(open(d / "C" / "out" / "phase_summary.csv")))
    scene = d.name.split("_")[0]
    g0 = groups.get(0)
    out["p50"] = float(g0["lat_p50"]) if g0 else None
    out["p99"] = float(g0["lat_p99"]) if g0 else None
    if scene == "e1":
        out["bw"] = bw(g0)
    elif scene in ("e2", "e2l"):
        out["bw"] = int(phase["bytes"]) / float(phase["makespan_ns"])
        per = [bw(r) for r in groups.values() if int(r["txns"])]
        out["core_min"], out["core_max"] = min(per), max(per)
        out["makespan"] = float(phase["makespan_ns"])
    else:
        out["bw"] = bw(g0)
        bg = [r for g, r in groups.items() if g != 0 and int(r["txns"])]
        out["makespan"] = (max(float(r["last_done_ns"]) for r in bg) -
                           min(float(r["first_issue_ns"]) for r in bg))
    links = j.get("mux_links") or []
    out["links_top0"] = [l["delivered"] for l in links[:8]]
    return out


def collect(roots):
    data, order = {}, []
    for root in roots:
        for d in sorted(root.iterdir()):
            if not d.is_dir() or not (d / "C").exists():
                continue
            scene, rest = d.name.split("_", 1)
            seed = 1
            if scene == "e3" and "_s" in rest:
                rest, s = rest.rsplit("_s", 1)
                seed = int(s)
            r = load_run(d)
            if r is None:
                continue
            if rest not in data:
                data[rest] = {}
                order.append(rest)
            data[rest].setdefault(scene, {})[seed] = r
    return order, data


def mean(v):
    v = [x for x in v if x is not None]
    return sum(v) / len(v) if v else None


def main():
    roots = [Path(a) for a in sys.argv[1:]] or [REPO / "out/lw_screen_v1"]
    order, data = collect(roots)
    ref_order = ["off", "dw12", "dw12L16", "s0_dw16L16"]
    order = [c for c in ref_order if c in order] + [c for c in order if c not in ref_order]
    table = {}
    for c in order:
        row = {}
        for s in SCENES:
            runs = data[c].get(s) or {}
            ok = [r for r in runs.values() if r["complete"]]
            if not runs:
                continue
            row[s] = {"n": len(runs), "complete": len(ok),
                      "bw": mean([r["bw"] for r in ok]),
                      "makespan": mean([r.get("makespan") for r in ok]),
                      "p50": mean([r["p50"] for r in ok]), "p99": mean([r["p99"] for r in ok]),
                      "core_min": mean([r.get("core_min") for r in ok]),
                      "core_max": mean([r.get("core_max") for r in ok]),
                      "lw": next(iter(runs.values()))["lw"],
                      "seeds": {k: {"bw": v["bw"], "makespan": v.get("makespan")} for k, v in runs.items()}}
        table[c] = row
    ref_e3 = (table.get("dw12") or {}).get("e3", {}).get("makespan")
    print(f"{'config':<14}{'E1 B/ns':>9}{'E1 p99':>8}{'E2 B/ns':>9}{'E2 min/max core':>17}{'E2L B/ns':>9}"
          f"{'E3 core B/ns':>13}{'E3 bg ns':>10}{'vs dw12':>8}{'n':>3}  lw stats (e3)")
    for c in order:
        r = table[c]
        e1, e2, e2l, e3 = r.get("e1", {}), r.get("e2", {}), r.get("e2l", {}), r.get("e3", {})
        f = lambda x, w=9, p=1: (f"{x:>{w}.{p}f}" if isinstance(x, (int, float)) else f"{'-':>{w}}")
        vs = (e3.get("makespan") / ref_e3 - 1) * 100 if e3.get("makespan") and ref_e3 else None
        mm = (f"{e2['core_min']:.0f}/{e2['core_max']:.0f}" if e2.get("core_min") else "-")
        lw = e3.get("lw") or {}
        lws = " ".join(f"{k}={lw[k]}" for k in ("retry", "inflight_max", "pool_max", "cong_samples", "w_mean_upd")
                       if lw.get(k) is not None)
        print(f"{c:<14}{f(e1.get('bw'))}{f(e1.get('p99'), 8, 0)}{f(e2.get('bw'))}{mm:>17}{f(e2l.get('bw'))}"
              f"{f(e3.get('bw'), 13)}{f(e3.get('makespan'), 10, 0)}{f(vs, 7)}%{e3.get('complete', 0):>3}  {lws}")
    out = HERE / "lw_screen.json"
    out.write_text(json.dumps({"roots": [str(r) for r in roots], "order": order, "table": table,
                               "metric": __doc__.split("Metrics", 1)[1].split("A run counts")[0].strip()},
                              indent=1) + "\n")
    print("wrote", out)


if __name__ == "__main__":
    main()
