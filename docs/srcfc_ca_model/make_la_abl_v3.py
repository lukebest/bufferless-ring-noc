#!/usr/bin/env python3
"""Lookahead / window ablation of the final scheme (la16) -> la_abl_v3.json.

  python3 docs/srcfc_ca_model/make_la_abl_v3.py      (re-runnable; run again while out/noc_la_abl_v3 is still filling up)

Input: out/noc_la_abl_v3 (collapse_batch.py --batch-alw-screen; 144 jobs = 6 configs x (3 + 6 + 5*3) cells), dir names
<scene>_<cfg>_s<seed> (hotspot_read inject_seed 1..3, uniform_read order_seed 0..5) and <scene>_<cfg>_j<seed> (collectives,
start_jitter_seed 0..2; scenes allgather_c4 gather alltoall allgather allreduce).
Configs (cfg name -> dst_win_read, dst_win_port, dst_win_lookahead; dst_win_write 0):
  w8L16 (8,1,16)  w12L16 (12,1,16)  w16L16 (16,1,16 = la16, the final scheme)  w16L0 (16,1,0 = window only, no lookahead)
  w16L4 (16,1,4)  w16L8 (16,1,8)
Completion detection = make_data_v3.read_run: the run counts only if C/summary.json exists, has no abort_note and
traffic.done == expected_txns (and run.json, which is written when the job ends, agrees with the config). Anything else is a
missing cell: makespan is null, 'n' per cell / 'missing_seeds' record how many seeds exist, and the cell is listed under
completeness.issues (status missing | not_finished = queued/running | incomplete | bad_config). Re-run when more finish.
Metrics as make_data_v3: four ops = makespan_ns of phase row 0; collectives = max(last_done_ns) - min(first_issue_ns).

Paired comparisons (% = cfg / ref - 1, same seed):
  hotspot_read  vs offp1 (hotspot_read_offp1_s<inject seed>, out/noc_robust_v3): port-1 control as a precaution
  uniform_read  vs offp1c (uniform_read_offp1c_s<order seed>, out/noc_la_abl_ref_v3: same-batch control, 6 seeds; uniform_read is
                not reproducible run-to-run, so the same-batch control is used instead of the older offp1 of noc_robust_v3).
  collectives   vs off, same start_jitter_seed (exactly the reference of make_coll_v3: noc_coll_dw_v3 j0, noc_coll_dw_j_v3 j1/j2).
Per scene: paired mean_pct = sum(cfg)/sum(ref) - 1 over the paired seeds (as make_robust_v3.paired), plus per-seed pct.
Per config summary: overall_mean_pct = mean of the per-cell % over ALL paired cells (each (scene, seed) cell counts once),
worst_case_pct / best_case_pct = max / min per-cell %, with the cell name; scene_mean_pct = mean over scenes of the paired scene means;
n_cells / n_paired / n_expected recorded. Statistics are over finished cells only (n recorded, never silently averaged).
Consistency check: w16L16 must equal la16 at the same seed: HR/UR vs out/noc_robust_v3 <scene>_la16_s<seed>, collectives vs
out/noc_coll_la_v3 <scene>_la16_j<seed> (should be identical: max_abs_diff_ns == 0). Cells of the reference that are not finished
are skipped (n_compared recorded).
Test hook: V3_OUT_ROOT / V3_JSON_DIR as in make_data_v3.py.
"""
import sys

from make_coll_v3 import ROOT0, ROOTJ, ROOTLA
from make_data_v3 import JSON_DIR, OUT, dump, mean, now, read_run, rel

CONFIGS = ["w8L16", "w12L16", "w16L16", "w16L0", "w16L4", "w16L8"]
CFG_DEF = {"w8L16": (8, 16), "w12L16": (12, 16), "w16L16": (16, 16), "w16L0": (16, 0), "w16L4": (16, 4), "w16L8": (16, 8)}
DESC = {"w16L16": "= la16 (final scheme)", "w16L0": "window 16 only, no lookahead"}
HR, UR = "hotspot_read", "uniform_read"
COLLS = ["allgather_c4", "gather", "alltoall", "allgather", "allreduce"]
SCENES = [HR, UR] + COLLS
SEEDS = {HR: [1, 2, 3], UR: [0, 1, 2, 3, 4, 5], **{c: [0, 1, 2] for c in COLLS}}
SEED_FIELD = {HR: "inject_seed", UR: "order_seed", **{c: "start_jitter_seed" for c in COLLS}}
ROOT = OUT / "noc_la_abl_v3"
ROBUST = OUT / "noc_robust_v3"


def cell_dir(sc, cfg, s):
    return ROOT / (f"{sc}_{cfg}_s{s}" if sc in (HR, UR) else f"{sc}_{cfg}_j{s}")


def ref_dir(sc, s):
    """(name, dir) of the paired reference of (scene, seed)"""
    if sc == UR:   # same-batch reference (same alw-screen batch style, 6 workers): out/noc_la_abl_ref_v3
        return "offp1", OUT / "noc_la_abl_ref_v3" / f"{sc}_offp1c_s{s}"
    if sc == HR:
        return "offp1", ROBUST / f"{sc}_offp1_s{s}"
    root = ROOT0 if s == 0 else ROOTJ                  # make_coll_v3.run_dir for cfg off
    return "off", root / f"{sc}_off_j{s}"


def la16_dir(sc, s):
    """independent la16 run of the same cell (consistency check)"""
    if sc in (HR, UR):
        return ROBUST / f"{sc}_la16_s{s}"
    return ROOTLA / f"{sc}_la16_j{s}"


def sig_issue(cfg, sc, s, run):
    m, (w, la) = run["meta"], CFG_DEF[cfg]
    bad = [f"{k}={m[k]} (want {v})" for k, v in (("dst_win_read", w), ("dst_win_write", 0), ("dst_win_port", 1), ("dst_win_lookahead", la))
           if k in m and m[k] != v]
    if SEED_FIELD[sc] in m and m[SEED_FIELD[sc]] != s:
        bad.append(f"{SEED_FIELD[sc]}={m[SEED_FIELD[sc]]} (want {s})")
    return ",".join(bad)


def scan_unexpected():
    names = {cell_dir(sc, c, s).name for sc in SCENES for c in CONFIGS for s in SEEDS[sc]}
    return sorted(p.name for p in ROOT.iterdir() if p.is_dir() and p.name not in names) if ROOT.is_dir() else []


def main():
    cells, issues, sig_issues, builds = {}, [], [], {}
    refcache = {}
    n_exp = n_ok = 0
    ref_missing = []
    for sc in SCENES:
        for s in SEEDS[sc]:
            rn, rd = ref_dir(sc, s)
            r = read_run(rd, sc)
            refcache[(sc, s)] = r
            if r["status"] != "ok":
                ref_missing.append({"scene": sc, "seed": s, "ref": rn, "dir": r["dir"], "status": r["status"]})
    for cfg in CONFIGS:
        cells[cfg] = {}
        for sc in SCENES:
            smp, src, deltas, refv = {}, {}, {}, {}
            for s in SEEDS[sc]:
                n_exp += 1
                r = read_run(cell_dir(sc, cfg, s), sc)
                if r["status"] == "ok":
                    sg = sig_issue(cfg, sc, s, r)
                    if sg:
                        r["status"], r["abort"] = "bad_config", sg
                        sig_issues.append({"scene": sc, "cfg": cfg, "seed": s, "dir": r["dir"], "detail": sg})
                if r["status"] == "ok":
                    n_ok += 1
                    smp[s], src[str(s)] = r["makespan"], r["dir"]
                    builds[r["build"]] = builds.get(r["build"], 0) + 1
                    rr = refcache[(sc, s)]
                    if rr["status"] == "ok":
                        refv[s] = rr["makespan"]
                        deltas[s] = (r["makespan"] / rr["makespan"] - 1) * 100
                else:
                    issues.append({"scene": sc, "cfg": cfg, "seed": s, "dir": r["dir"], "status": r["status"],
                                   "detail": f"done={r['done']}/{r['expected']} abort='{r['abort']}'" if r["status"] in ("incomplete", "bad_config", "error") else ""})
            com = sorted(deltas)
            cells[cfg][sc] = {
                "seeds": {str(k): smp[k] for k in sorted(smp)}, "n": len(smp), "expected_seeds": SEEDS[sc],
                "missing_seeds": [s for s in SEEDS[sc] if s not in smp],
                "mean": mean(list(smp.values())) if smp else None, "sources": src,
                "ref": ref_dir(sc, SEEDS[sc][0])[0], "ref_seeds": {str(k): refv[k] for k in sorted(refv)},
                "n_paired": len(com), "paired_seeds": com,
                "per_seed_pct": {str(k): deltas[k] for k in com},
                "mean_pct": (sum(smp[k] for k in com) / sum(refv[k] for k in com) - 1) * 100 if com else None,
            }

    # ---------------------------------------------------------------- per-config summary
    summary = {}
    for cfg in CONFIGS:
        allc = [(f"{sc}_{'s' if sc in (HR, UR) else 'j'}{k}", float(v), sc) for sc in SCENES
                for k, v in cells[cfg][sc]["per_seed_pct"].items()]
        scene_means = {sc: cells[cfg][sc]["mean_pct"] for sc in SCENES}
        got = [v for v in scene_means.values() if v is not None]
        w = max(allc, key=lambda x: x[1]) if allc else None
        b = min(allc, key=lambda x: x[1]) if allc else None
        summary[cfg] = {
            "n_cells": sum(cells[cfg][sc]["n"] for sc in SCENES), "n_paired": len(allc),
            "n_expected": sum(len(SEEDS[sc]) for sc in SCENES), "n_expected_paired": sum(len(SEEDS[sc]) for sc in SCENES),
            "overall_mean_pct": mean([x[1] for x in allc]) if allc else None,
            "worst_case_pct": w[1] if w else None, "worst_cell": w[0] if w else None,
            "best_case_pct": b[1] if b else None, "best_cell": b[0] if b else None,
            "scene_mean_pct": scene_means, "mean_of_scene_means_pct": mean(got) if got else None,
            "n_scenes": len(got),
        }

    # ---------------------------------------------------------------- consistency: w16L16 == la16 at the same seed
    cons_cells, mx = {}, None
    for sc in SCENES:
        for s in SEEDS[sc]:
            a = cells["w16L16"][sc]["seeds"].get(str(s))
            r = read_run(la16_dir(sc, s), sc)
            if a is None or r["status"] != "ok":
                continue
            d = abs(a - r["makespan"])
            cons_cells[f"{sc}_{s}"] = {"w16L16": a, "la16": r["makespan"], "abs_diff_ns": d, "la16_dir": r["dir"]}
            mx = d if mx is None else max(mx, d)
    consistency = {"n_compared": len(cons_cells), "max_abs_diff_ns": mx, "identical": None if mx is None else mx < 1e-6,
                   "nonzero": {k: v for k, v in cons_cells.items() if v["abs_diff_ns"] >= 1e-6}, "cells": cons_cells,
                   "reference": "HR/UR: out/noc_robust_v3 <scene>_la16_s<seed>; collectives: out/noc_coll_la_v3 <scene>_la16_j<seed>"}

    unexpected = scan_unexpected()
    out = {
        "generated": now(), "configs": CONFIGS,
        "config_defs": {c: {"dst_win_read": CFG_DEF[c][0], "dst_win_write": 0, "dst_win_port": 1, "dst_win_lookahead": CFG_DEF[c][1],
                            "description": DESC.get(c, "")} for c in CONFIGS},
        "scenes": SCENES, "expected_seeds": {sc: SEEDS[sc] for sc in SCENES}, "cells": cells, "summary": summary,
        "consistency_w16L16_vs_la16": consistency,
        "references": {"hotspot_read": "offp1 (noc_robust_v3, same inject seed)",
                       "uniform_read": "offp1 (noc_la_abl_ref_v3, rerun in the same batch style, same order seed; uniform_read is not reproducible run-to-run, see limits)",
                       "collectives": "off (noc_coll_dw_v3 j0, noc_coll_dw_j_v3 j1/j2; as make_coll_v3)"},
        "ref_missing": ref_missing,
        "completeness": {"expected": n_exp, "ok": n_ok, "complete": not issues, "issues": issues,
                         "config_signature_issues": sig_issues, "unexpected_dirs": unexpected, "builds": builds},
        "notes": ["makespan null / missing_seeds list = not finished yet; statistics use finished cells only (n per cell recorded)",
                  "UR reference = offp1c of out/noc_la_abl_ref_v3 (6 seeds, same batch style as the ablation); HR reference = offp1 of noc_robust_v3 (hotspot_read is bit-reproducible)",
                  "overall_mean_pct = mean of per-cell pct over all paired cells; mean_of_scene_means_pct = mean of per-scene paired means"],
    }
    dump(JSON_DIR / "la_abl_v3.json", out)

    # ---------------------------------------------------------------- report
    print(f"[complete] {n_ok}/{n_exp} cells finished in {rel(ROOT)}")
    miss_stat = {}
    for i in issues:
        miss_stat[i["status"]] = miss_stat.get(i["status"], 0) + 1
    print("  not finished by status:", miss_stat)
    for x in sig_issues:
        print("  CONFIG ISSUE", x)
    if unexpected:
        print("  unexpected dirs:", unexpected)
    if ref_missing:
        print("[refs not finished]", [(r["scene"], r["seed"], r["ref"]) for r in ref_missing])
    f = lambda v: "     n/a" if v is None else f"{v:+7.2f}%"
    print(f"\n{'cfg':8}{'cells':>7}{'paired':>8}  {'mean':>8} {'worst':>8} {'best':>8}  per-scene paired mean% (n)")
    for cfg in CONFIGS:
        sm = summary[cfg]
        per = " ".join(f"{sc[:12]}={'n/a' if cells[cfg][sc]['mean_pct'] is None else format(cells[cfg][sc]['mean_pct'], '+.1f')}({cells[cfg][sc]['n_paired']}/{len(SEEDS[sc])})" for sc in SCENES)
        print(f"{cfg:8}{sm['n_cells']:>3}/{sm['n_expected']:<3}{sm['n_paired']:>5}/{sm['n_expected_paired']:<3} {f(sm['overall_mean_pct'])} {f(sm['worst_case_pct'])} {f(sm['best_case_pct'])}  {per}")
        if sm["worst_cell"]:
            print(f"{'':8}worst {sm['worst_cell']}  best {sm['best_cell']}")
    print(f"\n[consistency] w16L16 vs la16: n_compared={consistency['n_compared']} max_abs_diff_ns={consistency['max_abs_diff_ns']} "
          f"identical={consistency['identical']}")
    for k, v in consistency["nonzero"].items():
        print("  DIFF", k, v)
    return 0


if __name__ == "__main__":
    sys.exit(main())
