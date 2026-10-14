#!/usr/bin/env python3
"""Aggregate an alw screening run (run_soc.py --batch-alw-screen) into alw_screen.json and print a table.

  MPLCONFIGDIR=/tmp/mpl artifacts/soc_sim/venv/bin/python docs/srcfc_ca_model/make_alw_screen.py [RUN_DIR ...]

Default RUN_DIR: out/alw_screen_new (further dirs, e.g. out/alw_screen_new2, are merged; later dir wins on a name clash).
Metrics (same definitions as make_dstwin_data.py / docs/cc_dstwin/make_report.py):
  four-op scenes (hotspot_read, uniform_read): makespan_ns of the first row of C/out/phase_summary.csv
  collectives: max(last_done_ns) - min(first_issue_ns) over all phase_summary.csv rows
A run counts only if summary.json has no abort_note and traffic.done == traffic.expected_txns.
Run dir layout: <run_dir>/<scene>_<config>[_s<seed>]/C/{summary.json,out/phase_summary.csv}
"""
import csv
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
SCENES = ["hotspot_read", "uniform_read", "allgather_c4", "gather", "alltoall", "allgather", "allreduce"]
HOT = "hotspot_read"
SEEDS = [1, 2, 3]
REFS = ["off", "srcfc", "dstwin12"]
BOUND = {"hotspot_read": 13821.0, "uniform_read": 3072.0}
ALW_KEYS = ["sig", "winit", "wmin", "wmax", "md_shift", "ai", "ai_shift", "cut_gap", "rtt_ns", "share",
            "mux_mode", "mux_k", "multi"]
ALW_STAT_KEYS = ["issues", "samples", "congested", "cuts", "cut_gated", "incs", "marks", "marked_txns",
                 "mux_dat_seen", "mux_multi_gated", "share_suppressed", "probes", "probes_over",
                 "w_issue_mean", "w_min_seen", "w_max_seen", "w_mean_upd", "w_final_mean", "w_final_min",
                 "w_final_max"]


def load_run(d):
    """-> dict(makespan, complete, done, expected, abort, alw, ...) or None when not run."""
    sj = d / "C" / "summary.json"
    if not sj.exists():
        return None
    j = json.loads(sj.read_text())
    tr = j.get("traffic") or {}
    out = {"done": tr.get("done"), "expected": tr.get("expected_txns"), "abort": j.get("abort_note") or "",
           "ticks": j.get("ticks"), "alw": j.get("alw") or {}, "dstwin_blocked": j.get("dstwin_blocked"),
           "dst_win_read": j.get("dst_win_read"), "cc_scheme": j.get("cc_scheme")}
    out["complete"] = (not out["abort"]) and out["done"] is not None and out["done"] == out["expected"]
    try:
        rows = list(csv.DictReader(open(d / "C" / "out" / "phase_summary.csv")))
    except Exception:
        rows = []
    out["makespan"] = None
    if rows:
        scene = d.name
        if scene.startswith(HOT) or scene.startswith("uniform_read"):
            out["makespan"] = float(rows[0]["makespan_ns"])
        else:
            out["makespan"] = max(float(r["last_done_ns"]) for r in rows) - min(float(r["first_issue_ns"]) for r in rows)
    return out


def mean(v):
    return sum(v) / len(v)


def pct(a, b):
    return None if a is None or b is None else (a / b - 1) * 100


def run_meta(d):
    try:
        m = json.loads((d / "run.json").read_text())
        return {k: m.get(k) for k in ("bottom_flit_bytes", "bottom_latency_source", "dst_win_read", "dst_win_port",
                                      "alw_sig", "build")}
    except Exception:
        return {}


def collect(roots):
    """-> configs (ordered), data[config][scene] = {seed: run}"""
    data, order, meta = {}, [], {}
    for root in roots:
        for d in sorted(root.iterdir()):
            if not d.is_dir() or not (d / "C").exists():
                continue
            name = d.name
            for scene in SCENES:
                if name.startswith(scene + "_"):
                    rest = name[len(scene) + 1:]
                    break
            else:
                continue
            seed = 0
            if scene == HOT:
                rest, _, s = rest.rpartition("_s")
                seed = int(s)
            r = load_run(d)
            if r is None:
                continue
            r["dir"] = str(d)
            if rest not in order:
                order.append(rest)
            data.setdefault(rest, {}).setdefault(scene, {})[seed] = r
            meta.setdefault(rest, run_meta(d))
    return order, data, meta


def scene_value(runs, scene):
    """-> (mean, min, max, n_complete, n_expected, per-seed dict)"""
    exp = SEEDS if scene == HOT else [0]
    per = {s: runs[s]["makespan"] for s in exp if s in runs and runs[s]["complete"]}
    vals = list(per.values())
    if not vals:
        return None, None, None, 0, len(exp), per
    return mean(vals), min(vals), max(vals), len(vals), len(exp), per


def main():
    roots = [Path(a).resolve() for a in sys.argv[1:]] or [REPO / "out" / "alw_screen_new"]
    order, data, meta = collect(roots)
    refs = [c for c in REFS if c in order]
    cfgs = refs + [c for c in order if c not in REFS]
    result = {"run_dirs": [str(r) for r in roots], "scenes": SCENES, "bound_ns": BOUND, "configs": {},
              "metric": "hotspot/uniform_read: phase_summary row0 makespan_ns; collectives: max last_done - min first_issue"}
    incomplete = []
    for c in cfgs:
        ent = {"meta": meta.get(c, {}), "scenes": {}, "alw": {}}
        for sc in SCENES:
            runs = data[c].get(sc, {})
            m, lo, hi, n, exp, per = scene_value(runs, sc)
            if n < exp:
                incomplete.append((c, sc, f"{n}/{exp} complete"))
            for s, r in runs.items():
                if not r["complete"]:
                    incomplete.append((c, sc + (f"_s{s}" if sc == HOT else ""),
                                       f"done={r['done']}/{r['expected']} abort='{r['abort']}'"))
            ent["scenes"][sc] = {"mean": m, "min": lo, "max": hi, "n": n, "expected": exp,
                                 "seeds": {str(s): v for s, v in sorted(per.items())},
                                 "done": {str(s): [r["done"], r["expected"]] for s, r in sorted(runs.items())}}
            if any(r["alw"].get("sig") not in (None, "off") for r in runs.values()):
                a = {}
                for s, r in sorted(runs.items()):
                    a[str(s)] = {k: r["alw"].get(k) for k in ALW_STAT_KEYS}
                ent["alw"][sc] = a
                ent["alw_cfg"] = {k: next(iter(runs.values()))["alw"].get(k) for k in ALW_KEYS}
        result["configs"][c] = ent
    # percentages
    for c in cfgs:
        for sc in SCENES:
            e = result["configs"][c]["scenes"][sc]
            for ref in ("off", "dstwin12"):
                rm = result["configs"].get(ref, {}).get("scenes", {}).get(sc, {}).get("mean")
                e["vs_" + ref + "_pct"] = pct(e["mean"], rm)
    result["incomplete"] = incomplete
    # winner criteria
    crit = {}
    for c in cfgs:
        if c in REFS:
            continue
        s = result["configs"][c]["scenes"]
        coll = [x for x in SCENES[2:]]
        v = {"hotspot_vs_dstwin12_pct": s[HOT]["vs_dstwin12_pct"],
             "uniform_vs_off_pct": s["uniform_read"]["vs_off_pct"],
             "coll_vs_off_pct": {x: s[x]["vs_off_pct"] for x in coll}}
        ok_h = v["hotspot_vs_dstwin12_pct"] is not None and v["hotspot_vs_dstwin12_pct"] <= 5.0
        ok_u = v["uniform_vs_off_pct"] is not None and v["uniform_vs_off_pct"] <= 0.0
        ok_c = all(p is not None and p <= 3.0 for p in v["coll_vs_off_pct"].values())
        v.update(hotspot_ok=ok_h, uniform_ok=ok_u, collectives_ok=ok_c, winner=ok_h and ok_u and ok_c)
        crit[c] = v
    result["criteria"] = crit
    (HERE / "alw_screen.json").write_text(json.dumps(result, indent=1))
    print("wrote", HERE / "alw_screen.json")

    # ---- table
    def cell(c, sc):
        e = result["configs"][c]["scenes"][sc]
        if e["mean"] is None:
            return "n/a", "", ""
        t = f"{e['mean']:.0f}"
        if sc == HOT:
            t += f" [{e['min']:.0f}-{e['max']:.0f}]"
        if e["n"] < e["expected"]:
            t += f" ({e['n']}/{e['expected']})"
        f = lambda p: "" if p is None else f"{p:+.1f}%"
        return t, f(e["vs_off_pct"]), f(e["vs_dstwin12_pct"])
    w = 24
    print("\nmakespan ns (hotspot_read: mean of 3 seeds [min-max]); second line % vs off, third line % vs dstwin12")
    print(f"{'config':11}" + "".join(f"{sc:>{w if sc == HOT else 14}}" for sc in SCENES))
    for c in cfgs:
        cells = [cell(c, sc) for sc in SCENES]
        for i in range(3):
            print(f"{(c if i == 0 else ''):11}" + "".join(f"{cl[i]:>{w if sc == HOT else 14}}" for cl, sc in zip(cells, SCENES)))
    print("\nbound: hotspot_read 13821, uniform_read 3072")
    print("\nalw stats (per config, summed over seeds/scenes: cuts, marks; mean of w_mean_upd; min of w_min_seen, max of w_max_seen)")
    for c in cfgs:
        if c in REFS:
            continue
        a = result["configs"][c]["alw"]
        print(f"  {c}: " + ", ".join(
            f"{sc}: cuts={sum(x['cuts'] or 0 for x in a[sc].values())} marks={sum(x['marks'] or 0 for x in a[sc].values())} "
            f"cong={sum(x['congested'] or 0 for x in a[sc].values())} "
            f"W[{min(x['w_min_seen'] for x in a[sc].values())},{max(x['w_max_seen'] for x in a[sc].values())}] "
            f"mean={mean([x['w_mean_upd'] for x in a[sc].values()]):.1f}" for sc in SCENES if sc in a))
    print("\ncriteria:")
    for c, v in crit.items():
        print(f"  {c:10} hot_vs_dw12={v['hotspot_vs_dstwin12_pct']:+.1f}% ({'ok' if v['hotspot_ok'] else 'FAIL'}) "
              f"uni_vs_off={v['uniform_vs_off_pct']:+.1f}% ({'ok' if v['uniform_ok'] else 'FAIL'}) "
              f"coll_worst={max(v['coll_vs_off_pct'].values()):+.1f}% ({'ok' if v['collectives_ok'] else 'FAIL'}) "
              f"-> {'WINNER' if v['winner'] else 'no'}"
              if None not in (v['hotspot_vs_dstwin12_pct'], v['uniform_vs_off_pct']) and None not in v['coll_vs_off_pct'].values()
              else f"  {c:10} incomplete data")
    if incomplete:
        print("\nINCOMPLETE runs:")
        for x in incomplete:
            print("  ", *x)
    else:
        print("\nall runs complete (done == expected, no abort)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
