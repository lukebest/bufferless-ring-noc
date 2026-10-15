#!/usr/bin/env python3
"""Aggregate the lookahead screen on the real top die (out/la_screen_v3) into la_screen_v3.json.

  MPLCONFIGDIR=/tmp/mpl artifacts/soc_sim/venv/bin/python docs/srcfc_ca_model/make_la_screen.py [--skip=NAME,..] [RUN_DIR]

RUN_DIR (default out/la_screen_v3) holds run_soc.py --batch-alw-screen runs, layout
<scene>_<config>[_s<seed>|_j<seed>]/C/{summary.json,out/phase_summary.csv,out/ha_counts.csv}:
  hotspot_read: inject seeds 1,2,3; uniform_read: order seeds 0,1,2 (_s); collectives: start-jitter seeds 0,1,2 (_j).
Collective references (off, srcfc, dstwin12 = rec) come from out/noc_coll_dw_v3 (j0) and out/noc_coll_dw_j_v3
(j1, j2) when finished; missing runs are listed under "notes".
Metrics (same as make_alw_screen.py): hotspot/uniform_read = makespan_ns of phase_summary row 0; collectives =
max(last_done_ns) - min(first_issue_ns). A run counts only if no abort_note and done == expected_txns.
Percentages compare means over the seeds both configs completed.
Winner: hotspot_read mean <= dstwin12 + 5 %, uniform_read mean <= off + 1 %, every collective mean <= off + 3 %.
hot12_share (hotspot runs) = share of tx_dat sent by the 12 busiest HAs (workload-mix check, expect ~17/32).
"""
import csv
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import make_alw_screen as m  # noqa: E402

REPO = m.REPO
HOT = m.HOT
UR = "uniform_read"
SCENES = ["hotspot_read", "uniform_read", "allgather_c4", "gather", "alltoall", "allgather", "allreduce"]
SEEDS = {HOT: [1, 2, 3], UR: [0, 1, 2]}
COLL_SEEDS = [0, 1, 2]
REFS = ["off", "srcfc", "dstwin12"]
COLL_REF_DIRS = [REPO / "out" / "noc_coll_dw_v3", REPO / "out" / "noc_coll_dw_j_v3"]
COLL_REF_NAMES = {"off": "off", "srcfc": "srcfc", "rec": "dstwin12"}
CHECK_KEYS = ["op", "traffic_pattern", "txns_per_pair", "bytes_per_txn", "outstanding", "top_dies", "dst_win_read",
              "dst_win_write", "dst_win_port", "collective_chunks", "bottom_flit_bytes", "bottom_latency_source",
              "top_source", "flow_control", "alw_sig", "hotspot_frac", "open_loop", "sample_every"]


def seeds_of(sc):
    return SEEDS.get(sc, COLL_SEEDS)


def split_name(name):
    for sc in SCENES:
        if name.startswith(sc + "_"):
            return sc, name[len(sc) + 1:]
    return None, None


def parse(root, ref_map=None):
    """-> {config: {scene: {seed: run}}}; ref_map renames configs (collective reference dirs)."""
    out = {}
    if not root.exists():
        return out
    for d in sorted(root.iterdir()):
        if not d.is_dir() or not (d / "C").exists():
            continue
        sc, rest = split_name(d.name)
        if sc is None:
            continue
        cfg, _, tail = rest.rpartition("_")
        seed = int(tail[1:])
        if ref_map is not None:
            if cfg not in ref_map or sc in (HOT, UR):
                continue
            cfg = ref_map[cfg]
        r = m.load_run(d)
        if r is None:
            continue
        r["dir"] = str(d)
        r["meta"] = run_meta(d)
        out.setdefault(cfg, {}).setdefault(sc, {})[seed] = r
    return out


def run_meta(d):
    try:
        j = json.loads((d / "run.json").read_text())
    except Exception:
        return {}
    meta = {k: j.get(k) for k in CHECK_KEYS if k in j}
    return meta


def hot_share(run):
    rows = list(csv.DictReader(open(Path(run["dir"]) / "C" / "out" / "ha_counts.csv")))
    tx = sorted((int(r["tx_dat"]) for r in rows), reverse=True)
    return sum(tx[:12]) / sum(tx) if sum(tx) else None


def bypass(run):
    j = json.loads((Path(run["dir"]) / "C" / "summary.json").read_text())
    return {"la": j.get("dst_win_lookahead"), "n": j.get("look_bypassed"), "max": j.get("look_dist_max"),
            "mean": j.get("look_dist_mean"), "done": (j.get("traffic") or {}).get("done")}


def scene_entry(runs, sc):
    per = {s: r["makespan"] for s, r in runs.items() if r["complete"]}
    vals = list(per.values())
    e = {"mean": m.mean(vals) if vals else None, "min": min(vals) if vals else None,
         "max": max(vals) if vals else None, "n": len(vals), "expected": len(seeds_of(sc)),
         "seeds": {str(s): v for s, v in sorted(per.items())},
         "done": {str(s): [r["done"], r["expected"]] for s, r in sorted(runs.items())}}
    return e


def common_pct(a, b, sc):
    """% of a's mean over b's mean, over the seeds both completed."""
    if a is None or b is None:
        return None
    s = [k for k in a["seeds"] if k in b["seeds"]]
    if not s:
        return None
    return m.pct(m.mean([a["seeds"][k] for k in s]), m.mean([b["seeds"][k] for k in s]))


def job_check(cfgs_runs):
    """Compare job-defining fields of reference vs LA runs, scene by scene."""
    diffs = []
    for sc in SCENES[2:]:
        la = next((r for c, v in cfgs_runs.items() if c not in REFS for r in v.get(sc, {}).values()), None)
        for ref in REFS:
            rr = next(iter(cfgs_runs.get(ref, {}).get(sc, {}).values()), None)
            if la is None or rr is None:
                continue
            for k in CHECK_KEYS:
                a, b = la["meta"].get(k), rr["meta"].get(k)
                if k in la["meta"] and k in rr["meta"] and a != b and k not in ("dst_win_read", "alw_sig"):
                    diffs.append((sc, ref, k, a, b))
    return diffs


def main():
    skip = set()
    root = REPO / "out" / "la_screen_v3"
    for a in sys.argv[1:]:
        if a.startswith("--skip="):
            skip.update(x for x in a[7:].split(",") if x)
        else:
            root = Path(a).resolve()
    data = parse(root)
    notes = []
    for rd in COLL_REF_DIRS:
        if not rd.exists():
            notes.append(f"{rd.name}: not present, collective references skipped")
            continue
        for cfg, scs in parse(rd, COLL_REF_NAMES).items():
            for sc, runs in scs.items():
                dst = data.setdefault(cfg, {}).setdefault(sc, {})
                for s, r in runs.items():
                    dst.setdefault(s, r)
    order = [c for c in REFS if c in data] + [c for c in data if c not in REFS and c not in skip]
    res = {"run_dirs": [str(root)] + [str(d) for d in COLL_REF_DIRS], "scenes": SCENES, "bound_ns": m.BOUND,
           "metric": "hotspot/uniform_read: phase_summary row0 makespan_ns; collectives: max last_done - min first_issue",
           "configs": {}}
    incomplete = []
    for c in order:
        ent = {"meta": next((r["meta"] for v in data[c].values() for r in v.values()), {}), "scenes": {},
               "bypass": {}, "hot12_share": {}}
        for sc in SCENES:
            runs = data[c].get(sc, {})
            e = scene_entry(runs, sc)
            ent["scenes"][sc] = e
            if runs or c not in REFS or sc in (HOT, UR):
                for s in seeds_of(sc):
                    r = runs.get(s)
                    if r is None:
                        incomplete.append((c, sc, f"seed {s} not run"))
                    elif not r["complete"]:
                        incomplete.append((c, sc, f"seed {s} done={r['done']}/{r['expected']} abort='{r['abort']}'"))
            b = {str(s): bypass(r) for s, r in sorted(runs.items())}
            if any((x["la"] or 0) > 1 for x in b.values()):
                ent["bypass"][sc] = b
            if sc == HOT:
                ent["hot12_share"] = {str(s): hot_share(r) for s, r in sorted(runs.items()) if r["complete"]}
        res["configs"][c] = ent
    for c in order:
        for sc in SCENES:
            e = res["configs"][c]["scenes"][sc]
            for ref in ("off", "dstwin12"):
                rs = res["configs"].get(ref, {}).get("scenes", {}).get(sc)
                e["vs_" + ref + "_pct"] = common_pct(e, rs, sc) if rs and c != ref else None
    crit = {}
    for c in order:
        if c in REFS:
            continue
        s = res["configs"][c]["scenes"]
        v = {"hotspot_vs_dstwin12_pct": s[HOT]["vs_dstwin12_pct"], "uniform_vs_off_pct": s[UR]["vs_off_pct"],
             "coll_vs_off_pct": {x: s[x]["vs_off_pct"] for x in SCENES[2:]}}
        ok_h = v["hotspot_vs_dstwin12_pct"] is not None and v["hotspot_vs_dstwin12_pct"] <= 5.0
        ok_u = v["uniform_vs_off_pct"] is not None and v["uniform_vs_off_pct"] <= 1.0
        ok_c = all(p is not None and p <= 3.0 for p in v["coll_vs_off_pct"].values())
        v.update(hotspot_ok=ok_h, uniform_ok=ok_u, collectives_ok=ok_c, winner=ok_h and ok_u and ok_c)
        crit[c] = v
    res["criteria"] = crit
    diffs = job_check(data)
    for d in diffs:
        notes.append("job definition differs (scene %s, ref %s, %s: LA %r vs ref %r)" % d)
    if not diffs:
        notes.append("job definition fields %s match between LA and reference collective runs" % CHECK_KEYS)
    res["incomplete"] = incomplete
    res["notes"] = notes
    out = HERE / "la_screen_v3.json"
    out.write_text(json.dumps(res, indent=1))
    print("wrote", out)

    def cell(c, sc):
        e = res["configs"][c]["scenes"][sc]
        if e["mean"] is None:
            return "n/a", "", ""
        t = f"{e['mean']:.0f} [{e['min']:.0f}-{e['max']:.0f}]"
        if e["n"] < e["expected"]:
            t += f" ({e['n']}/{e['expected']})"
        f = lambda p: "" if p is None else f"{p:+.1f}%"
        return t, f(e["vs_off_pct"]), f(e["vs_dstwin12_pct"])
    w = 22
    print("\nmakespan ns mean [min-max] over seeds; 2nd line % vs off, 3rd line % vs dstwin12")
    print(f"{'config':10}" + "".join(f"{sc:>{w}}" for sc in SCENES))
    for c in order:
        cells = [cell(c, sc) for sc in SCENES]
        for i in range(3):
            print(f"{(c if i == 0 else ''):10}" + "".join(f"{cl[i]:>{w}}" for cl in cells))
    print("\nhot-12 HA share of tx_dat (hotspot_read, per seed; expect ~0.531)")
    for c in order:
        h = res["configs"][c]["hot12_share"]
        print(f"  {c:10} " + " ".join(f"s{s}={v:.3f}" for s, v in h.items()))
    print("\nbypass stats (n, max dist, mean dist), per seed")
    for c in order:
        b = res["configs"][c]["bypass"]
        if b:
            print(f"  {c}: " + "; ".join(f"{sc}: " + "/".join(f"{x['n']},{x['max']},{x['mean']:.2f}" for x in b[sc].values())
                                         for sc in SCENES if sc in b))
    print("\ncriteria:")
    for c, v in crit.items():
        if None in (v["hotspot_vs_dstwin12_pct"], v["uniform_vs_off_pct"]) or None in v["coll_vs_off_pct"].values():
            print(f"  {c:10} incomplete data (hot={v['hotspot_vs_dstwin12_pct']} uni={v['uniform_vs_off_pct']} "
                  f"coll={v['coll_vs_off_pct']})")
            continue
        worst = max(v["coll_vs_off_pct"], key=v["coll_vs_off_pct"].get)
        print(f"  {c:10} hot_vs_dw12={v['hotspot_vs_dstwin12_pct']:+.1f}% ({'ok' if v['hotspot_ok'] else 'FAIL'}) "
              f"uni_vs_off={v['uniform_vs_off_pct']:+.1f}% ({'ok' if v['uniform_ok'] else 'FAIL'}) "
              f"coll_worst={v['coll_vs_off_pct'][worst]:+.1f}% [{worst}] ({'ok' if v['collectives_ok'] else 'FAIL'}) "
              f"-> {'WINNER' if v['winner'] else 'no'}")
    print("\nnotes:")
    for n in notes:
        print("  ", n)
    if incomplete:
        print("\nINCOMPLETE runs:")
        for x in incomplete:
            print("  ", *x)
    else:
        print("\nall runs complete (done == expected, no abort)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
