#!/usr/bin/env python3
"""Post-run tables for the r2 wrap-up: os ratios + CIs, LOO, starvation line."""
from __future__ import annotations

import argparse
import csv
import json
import math
import statistics
import sys
from collections import defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import inject_wait as iw  # noqa: E402
from pool import (  # noqa: E402
    AUDIT_T_QUOTE, INFER, LIB_DIR, OLD_3DIO_1785_MAP, ckey, mean,
    pool_gradients, t_ci, threshold_call,
)

TABLES = HERE / "tables"


def load_jsons(paths):
    rows, seen = [], set()
    for p in paths:
        if not Path(p).exists():
            continue
        data = json.loads(Path(p).read_text())
        for r in data.get("results") or []:
            key = (r.get("label"), r.get("seed"), r.get("outstanding"),
                   r.get("dest_shuffle"), r.get("baseline"),
                   r.get("top_3dio_place"))
            if key in seen:
                continue
            seen.add(key)
            rows.append(r)
    return rows


def write_csv(path, rows):
    if not rows:
        return
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)
    print("wrote", path, "rows", len(rows))


def paired_rels(rows, arm, ref_arm, *, os=None, place=None):
    """Same-seed arm/ref makespan ratios."""
    by = defaultdict(dict)
    for r in rows:
        if not r.get("dest_shuffle"):
            continue
        if os is not None and int(r.get("outstanding") or 0) != int(os):
            continue
        if place is not None and r.get("top_3dio_place") != place:
            continue
        if r.get("baseline") not in (arm, ref_arm):
            continue
        ms = r.get("makespan_ns")
        if not ms:
            continue
        by[(ckey(r), r.get("seed"), r.get("top_3dio_place"))].update(
            {r.get("baseline"): ms})
    out = []
    for (cls, seed, pl), d in by.items():
        if arm not in d or ref_arm not in d or not d[ref_arm]:
            continue
        out.append({
            "class": cls, "seed": seed, "place": pl,
            "arm": arm, "ref": ref_arm,
            "arm_ms": d[arm], "ref_ms": d[ref_arm],
            "rel": d[arm] / d[ref_arm],
        })
    return out


def agg_rels(pairs, os_val, place):
    rows = []
    by = defaultdict(list)
    for p in pairs:
        by[p["class"]].append(p["rel"])
    for cls, rs in sorted(by.items()):
        m, lo, hi = t_ci(rs)
        call, t = threshold_call(cls, m)
        n_lt = sum(1 for x in rs if x < 1)
        rows.append({
            "class": cls, "outstanding": os_val, "place": place,
            "n": len(rs),
            "mean_rel": None if m is None else round(m, 6),
            "ci95_lo": None if lo is None else round(lo, 6),
            "ci95_hi": None if hi is None else round(hi, 6),
            "sd": round(statistics.stdev(rs), 6) if len(rs) > 1 else 0.0,
            "min": round(min(rs), 6), "max": round(max(rs), 6),
            "n_lt1": n_lt,
            "T_c": t, "call": call,
        })
    return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("smoke_json", nargs="*", type=Path)
    parser.add_argument("--out", type=Path, default=TABLES)
    args = parser.parse_args()
    dumps = args.smoke_json or [
        Path("/workspace/out/p0198_r2/smoke_results.json"),
        Path("/workspace/out/p0198_r2_os16/smoke_results.json"),
        Path("/workspace/out/p0198_r2_os128/smoke_results.json"),
        Path("/workspace/out/p0198_r2_os512/smoke_results.json"),
        Path("/workspace/out/p0198_r2_loo/smoke_results.json"),
        Path("/workspace/out/p0198_shuf8/smoke_results.json"),
        Path("/workspace/out/p0198_os16/smoke_results.json"),
        Path("/workspace/out/p0198_os128/smoke_results.json"),
        Path("/workspace/out/p0198_os512/smoke_results.json"),
        Path("/workspace/out/p0198_loo/smoke_results.json"),
    ]
    rows = load_jsons(dumps)
    args.out.mkdir(parents=True, exist_ok=True)
    print("AUDIT_T quoted:", AUDIT_T_QUOTE)
    print("LIB_DIR:", LIB_DIR)
    print("OLD_3DIO_1785_MAP:", OLD_3DIO_1785_MAP)
    print("loaded", len(rows), "result rows")

    shuf = [r for r in rows if r.get("dest_shuffle") and r.get("available")]
    places = sorted({r.get("top_3dio_place") or "unknown" for r in shuf})
    os_vals = sorted({int(r.get("outstanding") or 16) for r in shuf})

    # --- dest-shuffle spread ---
    spread_rows = []
    by = defaultdict(list)
    for r in shuf:
        by[(ckey(r), r.get("baseline"), r.get("outstanding"),
            r.get("top_3dio_place"))].append(r)
    for (cls, arm, os_, pl), xs in sorted(by.items()):
        ms = [x.get("makespan_ns") for x in xs if x.get("makespan_ns")]
        if not ms:
            continue
        spread_rows.append({
            "class": cls, "arm": arm, "outstanding": os_, "place": pl,
            "n": len(ms),
            "mean_ms": round(statistics.mean(ms), 3),
            "sd": round(statistics.pstdev(ms), 3) if len(ms) > 1 else 0.0,
            "min": round(min(ms), 3), "max": round(max(ms), 3),
        })
    write_csv(args.out / "dest_shuffle_spread.csv", spread_rows)

    # --- rel to none, with t CI, per os × place × arm ---
    knob_rows = []
    print("\n## knobs vs none (dest-shuffle mean rel, t 95% CI)")
    for pl in places:
        for os_ in os_vals:
            for arm in sorted({r.get("baseline") for r in shuf
                               if r.get("baseline") != "none"}):
                pairs = paired_rels(shuf, arm, "none", os=os_, place=pl)
                recs = agg_rels(pairs, os_, pl)
                for rec in recs:
                    rec["arm"] = arm
                    knob_rows.append(rec)
                    if rec["call"] != "~" or (
                            rec["mean_rel"] is not None and rec["mean_rel"] < 0.85):
                        print(
                            f"  os={os_} {pl} {arm:16} {rec['class']:20} "
                            f"{rec['mean_rel']} [{rec['ci95_lo']},{rec['ci95_hi']}] "
                            f"{rec['call']} T={rec['T_c']} n={rec['n']}"
                        )
    write_csv(args.out / "dest_shuffle_rel_to_none.csv", knob_rows)
    write_csv(args.out / "outstanding_rel_to_none.csv", knob_rows)

    # --- LOO vs sub_rr, per os ---
    loo_rows = []
    print("\n## LOO vs sub_rr ON")
    for pl in places:
        for os_ in os_vals:
            for arm in sorted({r.get("baseline") for r in shuf
                               if str(r.get("baseline") or "").startswith("loo_")
                               or r.get("baseline") == "lib_all_on"}):
                pairs = paired_rels(shuf, arm, "sub_rr", os=os_, place=pl)
                recs = agg_rels(pairs, os_, pl)
                for rec in recs:
                    rec["arm"] = arm
                    rec["mean_rel_to_sub_rr"] = rec.pop("mean_rel")
                    loo_rows.append(rec)
                    print(
                        f"  os={os_} {pl} {arm:20} {rec['class']:20} "
                        f"{rec['mean_rel_to_sub_rr']} {rec['call']} "
                        f"[{rec['ci95_lo']},{rec['ci95_hi']}]"
                    )
    write_csv(args.out / "loo_vs_sub_rr.csv", loo_rows)

    # --- outstanding / FC ---
    fc_rows = []
    for r in shuf:
        fcb = r.get("fc_blocked_total")
        if r.get("output") and fcb is None:
            try:
                s = iw.analyze_run(Path(r["output"]), write=False)
                fcb = s.get("fc_blocked_total")
            except Exception:
                fcb = None
        fc_rows.append({
            "class": ckey(r), "arm": r.get("baseline"),
            "outstanding": r.get("outstanding"),
            "place": r.get("top_3dio_place"),
            "dest_shuffle": r.get("dest_shuffle"),
            "seed": r.get("seed"),
            "makespan_ns": r.get("makespan_ns"),
            "fc_blocked_total": fcb,
            "done": r.get("completed_txns"),
            "expected": r.get("expected_txns"),
        })
    write_csv(args.out / "outstanding_fc_os.csv", fc_rows)

    # --- starvation pooling ---
    print("\n## starvation line (S0∧S1∧S2∧S3)")
    summaries = []
    for r in shuf:
        if r.get("baseline") not in ("none", "sub_rr", "lib_all_on"):
            continue
        if not r.get("output"):
            continue
        try:
            s = iw.analyze_run(Path(r["output"]), write=False)
        except Exception as exc:
            print("skip", r.get("label"), exc)
            continue
        s["class"] = ckey(r)
        s["baseline"] = r.get("baseline")
        s["seed"] = r.get("seed")
        s["top_3dio_place"] = r.get("top_3dio_place")
        s["outstanding"] = r.get("outstanding")
        summaries.append(s)

    pool_rows = []
    groups = defaultdict(list)
    for s in summaries:
        groups[(s.get("baseline"), s.get("top_3dio_place"),
                s.get("outstanding"))].append(s)
    for (arm, place, os_), sums in sorted(groups.items(), key=lambda x: str(x[0])):
        for pool in ("all_inference",):
            for direction in ("cc", "cw"):
                for roles in (("aic",), ("ha",), ("dio_top",), ("dio_bot")):
                    for metric in ("end", "half"):
                        recs = pool_gradients(
                            sums, pool=pool, direction=direction, roles=roles,
                            metric=metric)
                        for rec in recs:
                            rec["arm"] = arm
                            rec["top_3dio_place"] = place
                            rec["outstanding"] = os_
                            pool_rows.append(rec)
    write_csv(args.out / "inject_wait_pooled.csv", pool_rows)

    starve_rows = [r for r in pool_rows if r.get("starve")]
    write_csv(args.out / "lib_all_on_starvation.csv", starve_rows)

    print("\n### starve hits")
    for rec in pool_rows:
        if rec.get("channel") not in ("req", "dat"):
            continue
        want = rec.get("starve") or (
            rec.get("roles") == "dio_top" and rec.get("channel") == "dat"
            and rec.get("ring") == 0 and rec.get("direction") == "cc"
            and rec.get("arm") == "lib_all_on")
        if not want:
            continue
        print(
            f"  starve={rec['starve']} os={rec['outstanding']} "
            f"{rec['top_3dio_place']} {rec['arm']} {rec['roles']} "
            f"die{rec['die']} r{rec['ring']} {rec['channel']} "
            f"{rec['direction']} {rec['metric']} "
            f"up={rec['mean_upstream']} down={rec['mean_downstream']} "
            f"R={rec['R']} R-3SE={rec['R_minus_3SE']} "
            f"seeds={rec['seeds_R_gt1']}/{rec['n_seeds']} "
            f"S0={rec['S0']} S1={rec['S1']} S2={rec['S2']} S3={rec['S3']}"
        )

    print("\n=== END ===")


if __name__ == "__main__":
    raise SystemExit(main())
