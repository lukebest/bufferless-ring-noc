#!/usr/bin/env python3
"""Collect the dstwin comparison data for the deck into dstwin_raw.json.

Run from anywhere:  MPLCONFIGDIR=/tmp/mpl artifacts/soc_sim/venv/bin/python docs/srcfc_ca_model/make_dstwin_data.py
Re-run whenever out/noc_oldsch_robust, out/noc_coll_dw or out/noc_coll_dw_j gain finished runs.

Sections
  four_ops    uniform/hotspot x read/write, schemes off srcfc dstwin etag_fc itag_age itag_deficit, per-seed + paired stats
  collectives 11 collective scenes, configs off srcfc rec w8 w16 (+ old schemes, seed 0 only), per-seed + paired stats
  area        area proxy / refined / per-deployment values
"""
import csv
import importlib.util
import json
import math
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
OUT = REPO / "out"

spec = importlib.util.spec_from_file_location("mr", REPO / "docs/cc_dstwin/make_report.py")
mr = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mr)

DATA = json.loads((HERE / "data.json").read_text())          # old deck data (seed 0 of old schemes)
CC = json.loads((REPO / "docs/cc_dstwin/data.json").read_text())  # dstwin report (robust means to check against)

OPS = ["uniform_read", "uniform_write", "hotspot_read", "hotspot_write"]
OLD = ["etag_fc", "itag_age", "itag_deficit"]
SCHEMES4 = ["off", "srcfc", "dstwin"] + OLD
COLL = ["broadcast", "gather", "reduce", "allgather", "allreduce", "alltoall",
        "broadcast_c32", "gather_c32", "reduce_c32", "allreduce_c32", "allgather_c4"]
OLD_SEEDS = {"uniform_read": [1, 2, 3], "uniform_write": [1, 2, 3], "hotspot_read": [2, 3], "hotspot_write": [2, 3]}
COLL_CFGS = ["off", "srcfc", "rec", "w8", "w16"]
COLL_J_CFGS = ["off", "srcfc", "rec"]
COLL_J_SEEDS = [1, 2]


def safe_load(d):
    """mr.load, but tolerate directories that are still being written."""
    try:
        return mr.load(d) if d.is_dir() else None
    except Exception:  # missing/partial csv while a run is in flight
        return None


def mean(v):
    return sum(v) / len(v)


def paired(cfg, ref):
    """cfg, ref: {seed: makespan}. Paired mean = sum(cfg)/sum(ref)-1 over common seeds."""
    com = sorted(set(cfg) & set(ref))
    if not com:
        return {"n": 0, "seeds": [], "mean_pct": None, "worst_pct": None, "best_pct": None}
    d = [(cfg[s] / ref[s] - 1) * 100 for s in com]
    return {"n": len(com), "seeds": com,
            "mean_pct": (sum(cfg[s] for s in com) / sum(ref[s] for s in com) - 1) * 100,
            "worst_pct": max(d), "best_pct": min(d)}


def stat_block(samples):
    if not samples:
        return {"seeds": {}, "n": 0, "mean": None, "min": None, "max": None}
    v = list(samples.values())
    return {"seeds": {str(k): samples[k] for k in sorted(samples)}, "n": len(v),
            "mean": mean(v), "min": min(v), "max": max(v)}


# ------------------------------------------------------------------ (1) four operations
def recompute_robust_samples():
    """Same sample collection as make_report.robust(): seed-0 baseline + sweeps, then noc_robust* dirs."""
    samples = {}

    def add(scene, r, seed, name):
        d = samples.setdefault((scene, mr.eff_key(scene, r)), {})
        if seed in d and abs(d[seed] - r["makespan"]) > 1e-6:
            print(f"WARN {scene} {mr.eff_key(scene, r)} s{seed}: makespan {d[seed]} != {r['makespan']} ({name})")
        d.setdefault(seed, r["makespan"])

    for scene in mr.SCENES:
        runs0 = [mr.load(mr.BASELINE / f"{scene}_off"), mr.load(mr.BASELINE / f"{scene}_srcfc")]
        for root in mr.SWEEPS:
            for d in sorted(root.glob(f"{scene}_*_dw*")):
                r = mr.load(d)
                if r:
                    runs0.append(r)
        for r in runs0:
            if r:
                add(scene, r, 0, "seed0")
        for root in sorted(OUT.glob("noc_robust*")):
            for d in sorted(root.glob(f"{scene}_*_s*")):
                seed = d.name.rsplit("_s", 1)[1]
                r = mr.load(d) if d.is_dir() and seed.isdigit() else None
                if r:
                    s = 0 if scene.startswith("hotspot") and int(seed) == 1 else int(seed)
                    add(scene, r, s, d.name)
    return samples


def load_old_scheme_seeds(scene, scheme):
    seeds = {0: DATA["makespan"][scene][scheme]}  # single baseline sample from out/noc_pareto4
    root = OUT / "noc_oldsch_robust"
    for s in OLD_SEEDS[scene]:
        r = safe_load(root / f"{scene}_{scheme}_s{s}")
        if r:
            seeds[s] = r["makespan"]
    return seeds


def build_four_ops():
    samples = recompute_robust_samples()
    four = {}
    checks = []
    print("[check] recomputed robust means vs docs/cc_dstwin/data.json")
    for scene in OPS:
        per = {"bound_ns": mr.BOUND_NS[scene], "schemes": {}}
        rec_key = mr.REC_KEY[scene]
        src = {"off": samples[(scene, "off")], "srcfc": samples[(scene, "srcfc")], "dstwin": samples[(scene, rec_key)]}
        for name, key in (("off", "off"), ("srcfc", "srcfc"), ("dstwin", rec_key)):
            got = mean(list(src[name].values()))
            want = CC["robust"][scene][key]["mean"]
            ok = abs(got - want) < 1e-6 and len(src[name]) == CC["robust"][scene][key]["n"]
            checks.append(ok)
            print(f"  {scene:14} {name:7} key={key:11} n={len(src[name]):2d} mean={got:9.2f} json={want:9.2f} "
                  f"n_json={CC['robust'][scene][key]['n']:2d} {'OK' if ok else 'MISMATCH'}")
            assert ok, f"robust mean mismatch for {scene} {name}"
        for sch in OLD:
            src[sch] = load_old_scheme_seeds(scene, sch)
        expect_old = [0] + OLD_SEEDS[scene]
        for sch in SCHEMES4:
            blk = stat_block(src[sch])
            blk["vs_srcfc"] = paired(src[sch], src["srcfc"])
            blk["vs_off"] = paired(src[sch], src["off"])
            blk["mean_over_bound"] = blk["mean"] / mr.BOUND_NS[scene] if blk["mean"] else None
            if sch in OLD:
                blk["expected_seeds"] = expect_old
                blk["complete"] = all(s in src[sch] for s in expect_old)
                blk["source"] = "seed 0: data.json (out/noc_pareto4); others: out/noc_oldsch_robust"
            else:
                blk["complete"] = True
                blk["source"] = "recomputed as make_report.robust(); " + ("rec key " + rec_key if sch == "dstwin" else sch)
            per["schemes"][sch] = blk
        four[scene] = per
    print(f"[check] all {len(checks)} recomputed means equal docs/cc_dstwin/data.json robust means: {all(checks)}")
    return four, all(checks)


# ------------------------------------------------------------------ (2) collectives
def load_coll(scene, cfg, seed, root):
    """Collective makespan = total over all phases: max(last_done_ns) - min(first_issue_ns) of phase_summary.csv
    (the definition behind data.json). Completeness as make_report.load: done == expected_txns, no abort_note."""
    run = root / f"{scene}_{cfg}_j{seed}"
    try:
        sj = run / "C" / "summary.json"
        if not sj.exists():
            return None
        j = json.loads(sj.read_text())
        tr = j.get("traffic") or {}
        if j.get("abort_note") or tr.get("done") != tr.get("expected_txns"):
            return None
        rows = list(csv.DictReader(open(run / "C" / "out" / "phase_summary.csv")))
        if not rows:
            return None
        return max(float(r["last_done_ns"]) for r in rows) - min(float(r["first_issue_ns"]) for r in rows)
    except Exception:  # run still being written
        return None


def root_read_rate():
    """gather_c32 seed 0: read phase (phase 1, root core reads 3840 x 512 B) rate = bytes / makespan_ns of that row.
    Implied RTT = W*512/rate for the windowed configs (Little: one core, one link, window W)."""
    out = {"scene": "gather_c32", "seed": 0, "phase": 1, "configs": {}}
    for cfg, w in (("off", None), ("rec", 12), ("w16", 16)):
        f = OUT / "noc_coll_dw" / f"gather_c32_{cfg}_j0" / "C" / "out" / "phase_summary.csv"
        try:
            rows = list(csv.DictReader(open(f)))
            r = next(x for x in rows if int(x["phase"]) == 1)
            rate = float(r["bytes"]) / float(r["makespan_ns"])
            out["configs"][cfg] = {"window": w, "bytes": float(r["bytes"]), "makespan_ns": float(r["makespan_ns"]),
                                   "rate_B_per_ns": rate, "implied_rtt_ns": None if w is None else w * 512 / rate}
        except Exception:
            out["configs"][cfg] = None
    print("[root_read_rate]", {k: (None if v is None else (round(v["rate_B_per_ns"], 1), v["implied_rtt_ns"] and round(v["implied_rtt_ns"], 1))) for k, v in out["configs"].items()})
    return out


def coll_summary(coll):
    """Per scheme, aggregated over the scenes that have paired data: geometric mean / worst / best."""
    out = {}
    for sch in ["off", "srcfc", "dstwin"] + OLD:
        for ref in ("srcfc", "off"):
            if sch == ref:
                continue
            rows = []
            for sc in COLL:
                p = coll[sc]["schemes"][sch]["vs_" + ref]
                if p["n"]:
                    rows.append((sc, p["mean_pct"], p["n"]))
            if not rows:
                out.setdefault(sch, {})["vs_" + ref] = {"n_scenes": 0}
                continue
            geo = math.exp(mean([math.log(1 + r[1] / 100) for r in rows])) - 1
            w = max(rows, key=lambda r: r[1])
            b = min(rows, key=lambda r: r[1])
            out.setdefault(sch, {})["vs_" + ref] = {
                "n_scenes": len(rows), "geomean_pct": geo * 100, "worst_pct": w[1], "worst_scene": w[0],
                "best_pct": b[1], "best_scene": b[0], "min_n": min(r[2] for r in rows), "max_n": max(r[2] for r in rows),
                "wins": sum(1 for r in rows if r[1] < -0.05), "losses": sum(1 for r in rows if r[1] > 0.05),
                "ties": sum(1 for r in rows if abs(r[1]) <= 0.05)}
    return out


def build_collectives():
    root0, rootj = OUT / "noc_coll_dw", OUT / "noc_coll_dw_j"
    coll = {}
    expected = found = 0
    repro = []
    for sc in COLL:
        samples = {c: {} for c in COLL_CFGS}
        for c in COLL_CFGS:
            expected += 1
            v = load_coll(sc, c, 0, root0)
            if v is not None:
                samples[c][0] = v
                found += 1
        for c in COLL_J_CFGS:
            for s in COLL_J_SEEDS:
                expected += 1
                v = load_coll(sc, c, s, rootj)
                if v is not None:
                    samples[c][s] = v
                    found += 1
        # reference baselines for the old schemes: the seed-0 numbers from data.json
        old0 = {"off": {0: DATA["makespan"][sc]["off"]}, "srcfc": {0: DATA["makespan"][sc]["srcfc"]}}
        schemes = {}
        for sch, key in (("off", "off"), ("srcfc", "srcfc"), ("dstwin", "rec")):
            schemes[sch] = stat_block(samples[key])
            schemes[sch]["expected_seeds"] = [0, 1, 2]
            schemes[sch]["complete"] = len(samples[key]) == 3
        for sch in OLD:
            schemes[sch] = stat_block({0: DATA["makespan"][sc][sch]})
            schemes[sch]["expected_seeds"] = [0]
            schemes[sch]["complete"] = True
            schemes[sch]["note"] = "single sample (out/noc_pareto4), seed 0"
        for sch in schemes:
            for ref in ("srcfc", "off"):
                if sch in OLD:
                    schemes[sch]["vs_" + ref] = paired(schemes[sch]["seeds"] and {int(k): v for k, v in schemes[sch]["seeds"].items()}, old0[ref])
                elif sch == ref:
                    schemes[sch]["vs_" + ref] = {"n": schemes[sch]["n"], "seeds": sorted(int(k) for k in schemes[sch]["seeds"]),
                                                 "mean_pct": 0.0 if schemes[sch]["n"] else None,
                                                 "worst_pct": 0.0 if schemes[sch]["n"] else None,
                                                 "best_pct": 0.0 if schemes[sch]["n"] else None}
                else:
                    cfgk = {"off": "off", "srcfc": "srcfc", "dstwin": "rec"}[sch]
                    schemes[sch]["vs_" + ref] = paired(samples[cfgk], samples[ref])
        sens = {}
        for c in ("w8", "w16"):
            sens[c] = {"makespan": samples[c].get(0),
                       "vs_rec_pct": None if (0 not in samples[c] or 0 not in samples["rec"]) else (samples[c][0] / samples["rec"][0] - 1) * 100,
                       "vs_srcfc_pct": None if (0 not in samples[c] or 0 not in samples["srcfc"]) else (samples[c][0] / samples["srcfc"][0] - 1) * 100,
                       "n": 1 if 0 in samples[c] else 0}
        coll[sc] = {"schemes": schemes, "sensitivity": sens, "data_json": {k: DATA["makespan"][sc][k] for k in ("off", "srcfc")}}
        for c in ("off", "srcfc"):
            new = samples[c].get(0)
            old = DATA["makespan"][sc][c]
            repro.append({"scene": sc, "cfg": c, "new": new, "data_json": old,
                          "match": None if new is None else abs(new - old) < 1e-6})
    done = [r for r in repro if r["match"] is not None]
    print(f"[check] collectives seed-0 reproduction: {sum(1 for r in done if r['match'])}/{len(done)} of "
          f"{len(repro)} off/srcfc cells present match data.json makespan")
    for r in repro:
        if r["match"] is False:
            print("  MISMATCH", r)
    print(f"[complete] collective runs found {found}/{expected}")
    summ = coll_summary(coll)
    return {"scenes": coll, "summary": summ, "repro": repro, "root_read_rate": root_read_rate(),
            "runs_found": found, "runs_expected": expected, "complete": found == expected}


# ------------------------------------------------------------------ (3) area
def build_area():
    scope = json.loads((HERE / "scope_raw.json").read_text())
    etag = json.loads((HERE / "etag_scope_raw.json").read_text())
    a = DATA["area"]
    return {
        "off": {"proxy": 1.0},
        # refined values from the old deck's area table (hand-derived from docs/uarch_top3.md bit counts)
        "srcfc": {"proxy": a["srcfc"], "refined": 1.0864, "all": 1.0864, "top": 1.0864},
        "itag_age": {"proxy": a["itag_age"], "refined": 1.010, "all": scope["area"]["itag_age"]["all"],
                     "top": scope["area"]["itag_age"]["top"]},
        "itag_deficit": {"proxy": a["itag_deficit"], "refined": 1.013, "all": scope["area"]["itag_deficit"]["all"],
                         "top": scope["area"]["itag_deficit"]["top"]},
        "etag_fc": {"proxy": a["etag_fc"], "all": etag["area"]["all"], "top": etag["area"]["top"]},
        "dstwin": {"proxy": CC["area"]["recommended"], "conservative": 1.1056, "w16": CC["area"]["off_dw16"]},
        "limit": 1.3,
    }


def main():
    four, ok = build_four_ops()
    for scene in OPS:
        for sch in OLD:
            b = four[scene]["schemes"][sch]
            print(f"[oldsch] {scene:14} {sch:13} n={b['n']} complete={b['complete']} seeds={sorted(map(int, b['seeds']))}")
    n_old = sum(four[s]["schemes"][c]["n"] for s in OPS for c in OLD)
    n_old_exp = sum(len(four[s]["schemes"][c]["expected_seeds"]) for s in OPS for c in OLD)
    old_runs_found = n_old - 12  # minus the 12 seed-0 data.json samples
    print(f"[complete] old-scheme robust runs found {old_runs_found}/{n_old_exp - 12}")
    coll = build_collectives()
    area = build_area()
    raw = {
        "ops": OPS, "collective_scenes": COLL, "four_ops": four, "collectives": coll, "area": area,
        "bound_ns": mr.BOUND_NS,
        "robust_check": {"all_equal": ok},
        "oldsch": {"runs_found": old_runs_found, "runs_expected": n_old_exp - 12, "complete": old_runs_found == n_old_exp - 12},
        # copied from the dstwin report for the parameter-selection slide
        "cc": {"robust": CC["robust"], "scenes": {s: {k: {"makespan": v["makespan"]} for k, v in d.items()} for s, d in CC["scenes"].items()},
               "recommended_area": CC["area"]["recommended"], "area": CC["area"]},
    }
    (HERE / "dstwin_raw.json").write_text(json.dumps(raw, indent=1, ensure_ascii=False))
    print("wrote", HERE / "dstwin_raw.json")


if __name__ == "__main__":
    sys.exit(main())
