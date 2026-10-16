#!/usr/bin/env python3
"""Seed-0 table of the re-simulated study (v3 data) -> data_v3.json, plus the helpers shared by the other *_v3 scripts.

  MPLCONFIGDIR=/tmp/mpl artifacts/soc_sim/venv/bin/python docs/srcfc_ca_model/make_data_v3.py     (python3 is enough)

Inputs (ONLY out/*_v3; nothing from docs/cc_dstwin, no old out/ dirs, no old json except 'area', see below)
  out/noc_pareto4_v3        4 ops x 11 schemes, seed 0 (order_seed 0, inject_seed 1)         -> makespan[four ops][scheme]
  out/noc_coll_dw_v3        7 collective scenes x 11 schemes, jitter seed 0 (dir <scene>_<scheme>_j0) -> makespan[collective][scheme]
  out/noc_uarch_top3_v3     <scene>_<scheme>_ua for the top-3 schemes of out/noc_rank10_v3/top3.json -> uarch[scene][<scheme>_ua]
  out/noc_rank10_v3/top3.json  only used to read the top-3 names and as a cross-check of the recomputed ranking/fronts
  docs/srcfc_ca_model/data.json  ONLY the 'area' block (model-based area proxy, independent of simulation; the old file is
                            otherwise obsolete). Cross-checked against 'area' in out/noc_rank10_v3/top3.json (computed by
                            makespan_report.pareto4_components).
Output: docs/srcfc_ca_model/data_v3.json with the schema of data.json:
  scenes (11: 4 ops + broadcast gather reduce allgather allreduce alltoall allgather_c4; *_c32 scenes are gone),
  schemes (11), makespan[scene][scheme], area[scheme], front[scene] (Pareto front over (area, makespan),
  recomputed from the new makespan table with makespan_report.area_makespan_front semantics: not dominated, sorted by
  (area, makespan, scheme)), uarch[scene]['<scheme>_ua'].
  Extra keys: rank10 (avg rank, top3, recomputed as makespan_report.emit_rank10_report), area_detail (replacement of the 'area'
  block of dstwin_raw.json: proxy/refined/all/top per scheme, rec/la16 dstwin area formula; 'refined' values are copied from the
  old deck), completeness, sources, notes.
Metric definitions (identical to make_alw_screen.py): four operations = makespan_ns of phase_summary.csv row 0;
collectives = max(last_done_ns) - min(first_issue_ns) over all phase rows.
A run counts only if summary.json has no abort_note and traffic.done == traffic.expected_txns (and, when run.json carries
the keys, bottom_flit_bytes 128, bottom_latency_source/top_source real, top_dies 12). Missing/unfinished cells are None
in makespan (never silently dropped) and listed in completeness; re-run the script as the batches finish.

This file also holds the helpers imported by make_robust_v3.py / make_coll_v3.py / make_misc_v3.py
(read_run, paired, stat_block, front, ...).
"""
import csv
import datetime
import json
import math
import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
OUT = Path(os.environ.get("V3_OUT_ROOT", REPO / "out"))       # test hook: V3_OUT_ROOT=<fixture out dir>
JSON_DIR = Path(os.environ.get("V3_JSON_DIR", HERE))          # test hook: where the *_v3.json files are written

OPS = ["uniform_read", "uniform_write", "hotspot_read", "hotspot_write"]
COLL_SCENES = ["broadcast", "gather", "reduce", "allgather", "allreduce", "alltoall", "allgather_c4"]
SCENES = OPS + COLL_SCENES                       # the 11 scenes of the v3 study (no *_c32)
RANK10 = OPS + ["broadcast", "gather", "reduce", "allgather", "allreduce", "alltoall"]
SCHEMES = ["off", "srcfc", "deficit", "dbid", "aimd_t20", "hat_t50", "ecn_t25", "tagwin",
           "itag_age", "itag_deficit", "etag_fc"]
TOTAL_BYTES = 46080 * 512
# same lower bounds as docs/cc_dstwin/make_report.py (Mux 96 x 80 B/ns; hotspot link share 18/32 -> 1707 B/ns)
BOUND_NS = {"uniform_read": TOTAL_BYTES / 7680, "uniform_write": TOTAL_BYTES / 7680,
            "hotspot_read": TOTAL_BYTES / 1707, "hotspot_write": TOTAL_BYTES / 1707}
EXPECT_CFG = {"bottom_flit_bytes": 128, "bottom_latency_source": "real", "top_source": "real", "top_dies": 12}
META_KEYS = ["scenario", "scheme", "sample_seed", "order_seed", "inject_seed", "start_jitter_seed", "dst_win_read",
             "dst_win_write", "dst_win_port", "dst_win_lookahead", "bottom_flit_bytes", "bottom_latency_source",
             "top_source", "top_dies", "alw_sig"]


# area-model constants of the old make_scope.py / make_etag_scope.py / makespan_report.pareto4_components (no simulation involved)
HW_TOP, HW_BOT = 36 * 12 * 6, 434 * 2 * 6        # highways carrying i-tag state per die type
IT_BITS = {"itag_age": 2, "itag_deficit": 30}     # i-tag state bits per highway
NI_TOP, NI_BOT, ET_BITS = 1248, 9864, 10          # e-tag: NIs per die type, bits per NI
AIC = 120                                         # 12 top dies x 10 cores


def dw_area(w, hold=False):
    """dstwin area proxy (pareto4_components): per core 8 counters + 2 window registers + 8 comparators, each bit_length(W)
    bits; hold=True adds the conservative per-port hold register (240 x 8 bits). The lookahead state is NOT modelled."""
    width = int(w).bit_length()
    return 1 + (AIC * (8 + 2 + 8) * width + (240 * 8 if hold else 0)) / 1e5


def area_detail(area):
    """replacement of the 'area' block of dstwin_raw.json (area[scheme].proxy/refined/all/top/conservative/w16)"""
    return {
        "off": {"proxy": 1.0},
        # 'refined' values are hand-derived in the old deck (docs/uarch_top3.md bit counts): copied, not recomputed
        "srcfc": {"proxy": area["srcfc"], "refined": 1.0864, "all": 1.0864, "top": 1.0864},
        "itag_age": {"proxy": area["itag_age"], "refined": 1.010, "all": 1 + IT_BITS["itag_age"] * (HW_TOP + HW_BOT) / 1e5,
                     "top": 1 + IT_BITS["itag_age"] * HW_TOP / 1e5},
        "itag_deficit": {"proxy": area["itag_deficit"], "refined": 1.013,
                         "all": 1 + IT_BITS["itag_deficit"] * (HW_TOP + HW_BOT) / 1e5, "top": 1 + IT_BITS["itag_deficit"] * HW_TOP / 1e5},
        "etag_fc": {"proxy": area["etag_fc"], "all": 1 + ET_BITS * (NI_TOP + NI_BOT) / 1e5, "top": 1 + ET_BITS * NI_TOP / 1e5},
        "rec": {"proxy": dw_area(12), "conservative": dw_area(12, True), "w16": dw_area(16)},          # old key 'dstwin'
        "la16": {"proxy": dw_area(16), "conservative": dw_area(16, True),
                 "note": "W16 formula; the lookahead state bits are not modelled by pareto4_components (needs a separate estimate)"},
        "limit": 1.3,
    }


# ------------------------------------------------------------------ small utilities
def rel(p):
    try:
        return str(Path(p).resolve().relative_to(REPO))
    except Exception:
        return str(p)


def mean(v):
    return sum(v) / len(v)


def std(v):
    """sample standard deviation (n-1); None for n < 2"""
    if len(v) < 2:
        return None
    m = mean(v)
    return math.sqrt(sum((x - m) ** 2 for x in v) / (len(v) - 1))


def pct(a, b):
    return None if a is None or b is None else (a / b - 1) * 100


def now():
    return datetime.datetime.now().isoformat(timespec="seconds")


def dump(path, obj):
    Path(path).write_text(json.dumps(obj, indent=1, ensure_ascii=False))
    print("wrote", rel(path))


def scene_kind(scene):
    return "op" if scene in OPS else "coll"


def seed_kind(scene):
    """which run.json field is the sampled seed of a four-op scene (inject seed for hotspot, order seed for uniform)"""
    return "inject_seed" if scene.startswith("hotspot") else "order_seed"


# ------------------------------------------------------------------ run loading
def read_run(d, scene):
    """Load one run directory. Never raises.
    -> dict(dir, status, makespan, done, expected, abort, meta, cc_scheme, build)
    status: ok | missing (no dir) | not_finished (dir without C/summary.json: queued or running) |
            incomplete (done != expected_txns or abort_note or empty phase table) |
            bad_config (run.json contradicts the v3 config: 128 B bottom flit, real latency/top, 12 top dies) | error
    makespan is only set for status ok."""
    d = Path(d)
    r = {"dir": rel(d), "status": "missing", "makespan": None, "done": None, "expected": None, "abort": "",
         "meta": {}, "cc_scheme": None, "build": None}
    if not d.is_dir():
        return r
    r["status"] = "not_finished"
    try:
        rj = d / "run.json"
        if rj.exists():
            m = json.loads(rj.read_text())
            r["meta"] = {k: m.get(k) for k in META_KEYS if k in m}
            r["build"] = Path(m.get("build") or "").name or None
        sj = d / "C" / "summary.json"
        if not sj.exists():
            return r
        j = json.loads(sj.read_text())
        tr = j.get("traffic") or {}
        r["done"], r["expected"] = tr.get("done"), tr.get("expected_txns")
        r["abort"] = j.get("abort_note") or ""
        r["cc_scheme"] = j.get("cc_scheme")
        bad = [f"{k}={r['meta'][k]}" for k, v in EXPECT_CFG.items() if k in r["meta"] and r["meta"][k] != v]
        ps = d / "C" / "out" / "phase_summary.csv"
        rows = list(csv.DictReader(open(ps))) if ps.exists() else []
        if r["abort"] or r["done"] is None or r["done"] != r["expected"] or not rows:
            r["status"] = "incomplete"
            return r
        if bad:
            r["status"] = "bad_config"
            r["abort"] = ",".join(bad)
            return r
        if scene_kind(scene) == "op":
            r["makespan"] = float(rows[0]["makespan_ns"])
        else:
            r["makespan"] = max(float(x["last_done_ns"]) for x in rows) - min(float(x["first_issue_ns"]) for x in rows)
        r["status"] = "ok"
    except Exception as e:  # run still being written
        r["status"] = "error"
        r["abort"] = f"{type(e).__name__}: {e}"
    return r


def issue(run, **kw):
    """completeness entry for a run that is not ok"""
    return {"dir": run["dir"], "status": run["status"],
            "detail": f"done={run['done']}/{run['expected']} abort='{run['abort']}'" if run["status"] in ("incomplete", "bad_config", "error") else "",
            **kw}


# ------------------------------------------------------------------ paired statistics
def stat_block(samples):
    """samples {seed: makespan} -> {seeds:{str:v}, n, mean, min, max, std}"""
    if not samples:
        return {"seeds": {}, "n": 0, "mean": None, "min": None, "max": None, "std": None}
    v = [samples[k] for k in sorted(samples)]
    return {"seeds": {str(k): samples[k] for k in sorted(samples)}, "n": len(v), "mean": mean(v),
            "min": min(v), "max": max(v), "std": std(v)}


def paired(cfg, ref, ref_name=None, ref_reason=None):
    """cfg, ref: {seed: makespan}. Paired mean = sum(cfg)/sum(ref) - 1 over the common seeds (as make_dstwin_data.paired);
    worst/best = max/min of the per-seed ratios. ref/ref_reason record which reference was used and why."""
    com = sorted(set(cfg) & set(ref))
    out = {"ref": ref_name, "ref_reason": ref_reason, "n": len(com), "seeds": com}
    if not com:
        out.update(mean_pct=None, worst_pct=None, best_pct=None, per_seed_pct={})
        return out
    d = {s: (cfg[s] / ref[s] - 1) * 100 for s in com}
    out.update(mean_pct=(sum(cfg[s] for s in com) / sum(ref[s] for s in com) - 1) * 100,
               worst_pct=max(d.values()), best_pct=min(d.values()), per_seed_pct={str(s): d[s] for s in com})
    return out


# ------------------------------------------------------------------ area / front / rank (makespan_report logic)
def area_makespan_front(items):
    """items: [{scheme, area, makespan}]; not dominated on (area, makespan), sorted like makespan_report.area_makespan_front"""
    keep = []
    for row in items:
        dominated = any(o["area"] <= row["area"] and o["makespan"] <= row["makespan"]
                        and (o["area"] < row["area"] or o["makespan"] < row["makespan"])
                        for o in items if o is not row)
        if not dominated:
            keep.append(row)
    return sorted(keep, key=lambda r: (r["area"], r["makespan"], r["scheme"]))


def rank10(makespan, area, schemes, scenes):
    """makespan_report.emit_rank10_report: per-scene rank (ties at 0.1 ns share the place, missing = last+1), mean rank,
    top3 = contenders (all but off) with avg_place <= 3."""
    rank = {}
    for scene in scenes:
        present = [(round(makespan[scene][s], 1), s) for s in schemes if makespan[scene].get(s) is not None]
        missing = [s for s in schemes if makespan[scene].get(s) is None]
        present.sort()
        place = 1
        for i, (v, s) in enumerate(present):
            if i == 0 or v != present[i - 1][0]:
                place = i + 1
            rank[(scene, s)] = place
        for s in missing:
            rank[(scene, s)] = len(present) + 1
    avg = [{"scheme": s, "avg_rank": sum(rank[(sc, s)] for sc in scenes) / len(scenes),
            "ranks": {sc: rank[(sc, s)] for sc in scenes}, "area": area.get(s)} for s in schemes]
    avg.sort(key=lambda r: (r["avg_rank"], r["scheme"]))
    cont = [r for r in avg if r["scheme"] != "off"]
    place = 1
    for i, r in enumerate(cont):
        if i > 0 and r["avg_rank"] != cont[i - 1]["avg_rank"]:
            place = i + 1
        r["avg_place"] = place
    return {"top3": [r["scheme"] for r in cont if r["avg_place"] <= 3], "average": avg}


# ------------------------------------------------------------------ seed-0 loaders
def load_pareto4():
    """{(scene, scheme): run} from out/noc_pareto4_v3 (44 expected: 4 ops x 11 schemes)"""
    root = OUT / "noc_pareto4_v3"
    return {(sc, s): read_run(root / f"{sc}_{s}", sc) for sc in OPS for s in SCHEMES}


def load_coll_seed0():
    """{(scene, scheme): run} from out/noc_coll_dw_v3 jitter seed 0 (77 expected: 7 scenes x 11 schemes)"""
    root = OUT / "noc_coll_dw_v3"
    return {(sc, s): read_run(root / f"{sc}_{s}_j0", sc) for sc in COLL_SCENES for s in SCHEMES}


def seed0_table(par=None, col=None):
    """-> makespan[scene][scheme] (None where not ok), runs {(scene,scheme): run}"""
    par = par or load_pareto4()
    col = col or load_coll_seed0()
    runs = {**par, **col}
    ms = {sc: {s: runs[(sc, s)]["makespan"] for s in SCHEMES} for sc in SCENES}
    return ms, runs


# ------------------------------------------------------------------ main: data_v3.json
def load_uarch(top3):
    """{scene: {'<scheme>_ua': ms}} for the top-3 schemes on the 10 rank scenes + issues"""
    root = OUT / "noc_uarch_top3_v3"
    ua, issues, found, expected = {}, [], 0, 0
    for sc in RANK10:
        for s in top3:
            expected += 1
            r = read_run(root / f"{sc}_{s}_ua", sc)
            if r["status"] == "ok":
                found += 1
                ua.setdefault(sc, {})[f"{s}_ua"] = r["makespan"]
            else:
                issues.append(issue(r, scene=sc, scheme=f"{s}_ua"))
    names = {f"{sc}_{s}_ua" for sc in RANK10 for s in top3}
    extra = sorted(p.name for p in root.iterdir() if p.is_dir() and p.name.endswith("_ua") and p.name not in names) if root.is_dir() else []
    return ua, issues, found, expected, extra


def main():
    old = json.loads((HERE / "data.json").read_text())
    area = {s: old["area"][s] for s in SCHEMES}
    ms, runs = seed0_table()
    issues = [issue(r, scene=k[0], scheme=k[1]) for k, r in runs.items() if r["status"] != "ok"]
    n_expected = len(runs)
    n_ok = n_expected - len(issues)

    front = {}
    for sc in SCENES:
        items = [{"scheme": s, "area": area[s], "makespan": ms[sc][s]} for s in SCHEMES if ms[sc][s] is not None]
        front[sc] = [r["scheme"] for r in area_makespan_front(items)]

    rk = rank10(ms, area, SCHEMES, RANK10)
    checks = {}
    t3f = OUT / "noc_rank10_v3" / "top3.json"
    top3 = rk["top3"]
    if t3f.exists():
        t3 = json.loads(t3f.read_text())
        checks["top3_file"] = t3["top3"]
        checks["top3_recomputed"] = rk["top3"]
        checks["top3_match"] = t3["top3"] == rk["top3"]
        checks["front_match_rank10_file_(10_scenes)"] = all(t3["pareto_front"][sc] == front[sc] for sc in RANK10)
        checks["rank_match_rank10_file"] = all(
            {r["scheme"]: r["ranks"] for r in t3["average"]}[s] == {r["scheme"]: r["ranks"] for r in rk["average"]}[s]
            for s in SCHEMES)
        a_file = {r["scheme"]: r["area"] for r in t3["average"]}
        checks["area_match_rank10_file"] = all(abs(a_file[s] - area[s]) < 5e-5 for s in SCHEMES)
        top3 = t3["top3"]
    ua, ua_issues, ua_found, ua_exp, ua_extra = load_uarch(top3)

    anchors = {"uniform_read": 4334.0, "uniform_write": 4769.2, "hotspot_read": 26844.6, "hotspot_write": 14104.6}
    checks["off_anchor"] = {sc: {"value": ms[sc]["off"], "expected": v, "ok": ms[sc]["off"] == v} for sc, v in anchors.items()}
    builds = {}
    for k, r in runs.items():
        builds.setdefault(r["build"], 0)
        builds[r["build"]] += 1

    data = {
        "generated": now(),
        "scenes": SCENES, "schemes": SCHEMES, "makespan": ms, "area": area, "front": front, "uarch": ua,
        "bound_ns": BOUND_NS,
        "rank10": {"scenes": RANK10, "top3": rk["top3"], "average": rk["average"]},
        "uarch_schemes": [f"{s}_ua" for s in top3],
        "area_detail": area_detail(area),
        "completeness": {
            "seed0": {"expected": n_expected, "ok": n_ok, "issues": issues},
            "uarch": {"expected": ua_exp, "ok": ua_found, "issues": ua_issues, "unexpected_dirs": ua_extra},
            "complete": not issues and not ua_issues,
        },
        "sources": {"four_ops": "out/noc_pareto4_v3/<scene>_<scheme> (order_seed 0, inject_seed 1)",
                    "collectives": "out/noc_coll_dw_v3/<scene>_<scheme>_j0 (start_jitter_seed 0)",
                    "uarch": "out/noc_uarch_top3_v3/<scene>_<scheme>_ua", "area": "docs/srcfc_ca_model/data.json 'area' (copied)",
                    "builds": builds},
        "checks": checks,
        "notes": ["area is a model-based number (makespan_report.pareto4_components) independent of the simulation; copied from "
                  "data.json and cross-checked against out/noc_rank10_v3/top3.json",
                  "front is recomputed from the v3 makespan table over 11 scenes (the rank10 file covers 10 scenes, allgather_c4 excluded)",
                  "*_c32 scenes (broadcast/gather/reduce/allreduce) were removed from the v3 study",
                  "uarch holds only finished runs; scenes with unfinished runs have fewer keys (see completeness.uarch)"],
    }
    dump(JSON_DIR / "data_v3.json", data)

    # ---- report
    print(f"[seed0] {n_ok}/{n_expected} runs ok ({sum(1 for r in runs if r[0] in OPS and runs[r]['status'] == 'ok')}/44 four-op, "
          f"{sum(1 for r in runs if r[0] in COLL_SCENES and runs[r]['status'] == 'ok')}/77 collective)")
    for i in issues:
        print("  NOT OK", i["status"], i["dir"], i["detail"])
    print(f"[uarch] {ua_found}/{ua_exp} runs ok (top3 {top3})")
    for i in ua_issues:
        print("  NOT OK", i["status"], i["dir"], i["detail"])
    if ua_extra:
        print("  unexpected uarch dirs:", ua_extra)
    print("[builds]", builds)
    print("[anchors] off seed 0:", {sc: (v["value"], "OK" if v["ok"] else f"MISMATCH expected {v['expected']}") for sc, v in checks["off_anchor"].items()})
    for k, v in checks.items():
        if k != "off_anchor":
            print(f"[check] {k}: {v}")
    print("[top3]", rk["top3"])
    print("[front]")
    for sc in SCENES:
        print(f"  {sc:14} {front[sc]}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
