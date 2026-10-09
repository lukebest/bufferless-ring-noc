#!/usr/bin/env python3
"""Post-run tables for the sign-off audit §6 items (except 12+2)."""
from __future__ import annotations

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
    AUDIT_T, AUDIT_T_QUOTE, INFER, ckey, mean, pool_gradients, threshold_call,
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
                   r.get("dest_shuffle"), r.get("baseline"))
            if key in seen:
                continue
            seen.add(key)
            rows.append(r)
    return rows


def rel_stats(pairs):
    """pairs: list of (arm, ref). Return mean, sd, min, max, n."""
    rs = []
    for a, b in pairs:
        if a is None or b is None or b == 0:
            continue
        rs.append(a / b)
    if not rs:
        return None
    return {
        "n": len(rs),
        "mean": round(statistics.mean(rs), 6),
        "sd": round(statistics.pstdev(rs), 6) if len(rs) > 1 else 0.0,
        "min": round(min(rs), 6),
        "max": round(max(rs), 6),
    }


def main():
    dumps = [
        Path("/workspace/out/p0198_shuf8/smoke_results.json"),
        Path("/workspace/out/p0198_os16/smoke_results.json"),
        Path("/workspace/out/p0198_os128/smoke_results.json"),
        Path("/workspace/out/p0198_os512/smoke_results.json"),
        Path("/workspace/out/p0198_loo/smoke_results.json"),
        Path("/workspace/out/p0198_liball/smoke_results.json"),
        Path("/workspace/out/p0198_p0221/smoke_results.json"),
    ]
    rows = load_jsons(dumps)
    TABLES.mkdir(parents=True, exist_ok=True)
    print("AUDIT_T quoted:", AUDIT_T_QUOTE)
    print("loaded", len(rows), "result rows")

    # --- dest-shuffle spread vs deterministic reference ---
    shuf = [r for r in rows if r.get("dest_shuffle") and r.get("available")]
    det = [r for r in rows if not r.get("dest_shuffle") and r.get("available")]
    det_ms = {(ckey(r), r.get("baseline")): r.get("makespan_ns") for r in det}

    spread_rows = []
    by = defaultdict(list)
    for r in shuf:
        by[(ckey(r), r.get("baseline"))].append(r)
    for (cls, arm), xs in sorted(by.items()):
        ms = [x.get("makespan_ns") for x in xs if x.get("makespan_ns")]
        if not ms:
            continue
        ref = det_ms.get((cls, arm))
        if cls == "weight_reread" and arm in ("none", "sub_rr", "lib_all_on"):
            # weight is a new load; old det 1060.6 is the labeled reference only
            pass
        st = {
            "class": cls, "arm": arm, "n": len(ms),
            "mean_ms": round(statistics.mean(ms), 3),
            "sd": round(statistics.pstdev(ms), 3) if len(ms) > 1 else 0.0,
            "min": round(min(ms), 3), "max": round(max(ms), 3),
            "det_reference_ms": ref,
        }
        spread_rows.append(st)
    with (TABLES / "dest_shuffle_spread.csv").open("w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(spread_rows[0].keys()) if spread_rows else ["class"])
        if spread_rows:
            w.writeheader()
            w.writerows(spread_rows)
    print("spread rows", len(spread_rows))

    # rel to dest-shuffle none, same seed
    none_ms = {(ckey(r), r.get("seed")): r.get("makespan_ns")
               for r in shuf if r.get("baseline") == "none"}
    rel_rows = []
    for r in shuf:
        if r.get("baseline") == "none":
            continue
        key = (ckey(r), r.get("seed"))
        ref = none_ms.get(key)
        if not ref:
            continue
        rel = r["makespan_ns"] / ref if ref else None
        call, t = threshold_call(ckey(r), rel)
        rel_rows.append({
            "class": ckey(r), "arm": r["baseline"], "seed": r["seed"],
            "arm_ms": r["makespan_ns"], "none_ms": ref, "rel": rel,
            "T_c": t, "call": call,
        })
    # aggregate mean rel per class×arm and apply T to the mean
    agg = defaultdict(list)
    for r in rel_rows:
        agg[(r["class"], r["arm"])].append(r["rel"])
    knob_rows = []
    print("\n## knobs vs audit T (dest-shuffle mean rel to none, same seed)")
    for (cls, arm), rs in sorted(agg.items()):
        m = statistics.mean(rs)
        call, t = threshold_call(cls, m)
        knob_rows.append({
            "class": cls, "arm": arm, "n": len(rs),
            "mean_rel": round(m, 6),
            "sd": round(statistics.pstdev(rs), 6) if len(rs) > 1 else 0.0,
            "min": round(min(rs), 6), "max": round(max(rs), 6),
            "T_c": t, "call": call,
        })
        if call != "~":
            print(f"  EXCEED {arm:16} {cls:20} mean_rel={m:.4f} T={t} {call} "
                  f"[{min(rs):.3f},{max(rs):.3f}]")
    with (TABLES / "dest_shuffle_rel_to_none.csv").open("w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(knob_rows[0].keys()) if knob_rows else ["class"])
        if knob_rows:
            w.writeheader()
            w.writerows(knob_rows)

    # LOO vs sub_rr
    sub_ms = {(ckey(r), r.get("seed")): r.get("makespan_ns")
              for r in shuf if r.get("baseline") == "sub_rr"}
    # also load loo from shuf (same dest-shuffle dump) plus loo dump
    loo_rows = []
    print("\n## LOO vs sub_rr ON (dest-shuffle)")
    loo_by = defaultdict(list)
    for r in shuf:
        if not str(r.get("baseline") or "").startswith("loo_") and r.get("baseline") != "lib_all_on":
            continue
        ref = sub_ms.get((ckey(r), r.get("seed")))
        if not ref:
            continue
        loo_by[(ckey(r), r.get("baseline"))].append(r["makespan_ns"] / ref)
    for (cls, arm), rs in sorted(loo_by.items()):
        m = statistics.mean(rs)
        call, t = threshold_call(cls, m)
        loo_rows.append({
            "class": cls, "arm": arm, "n": len(rs),
            "mean_rel_to_sub_rr": round(m, 6),
            "sd": round(statistics.pstdev(rs), 6) if len(rs) > 1 else 0.0,
            "min": round(min(rs), 6), "max": round(max(rs), 6),
            "T_c": t, "call": call,
        })
        print(f"  {arm:20} {cls:20} {m:.4f} {call} T={t} n={len(rs)}")
    if loo_rows:
        with (TABLES / "loo_vs_sub_rr.csv").open("w", newline="") as fh:
            w = csv.DictWriter(fh, fieldnames=list(loo_rows[0].keys()))
            w.writeheader()
            w.writerows(loo_rows)

    # outstanding / FC
    print("\n## outstanding sweep fc_blocked")
    fc_rows = []
    for r in rows:
        if r.get("outstanding") not in (16, 128, 512) and "os" not in str(r.get("label") or ""):
            # include dest-shuffle os16-equivalent (outstanding 16)
            if r.get("dest_shuffle") and r.get("baseline") in (
                    "none", "srcfc", "exp_srcfc", "lib_all_on"):
                pass
            else:
                continue
        out = r.get("output")
        fcb = r.get("fc_blocked_total")
        if out and fcb is None:
            try:
                s = iw.analyze_run(Path(out), write=False)
                fcb = s.get("fc_blocked_total")
            except Exception:
                fcb = None
        rec = {
            "class": ckey(r), "arm": r.get("baseline"),
            "outstanding": r.get("outstanding"),
            "dest_shuffle": r.get("dest_shuffle"),
            "seed": r.get("seed"),
            "makespan_ns": r.get("makespan_ns"),
            "fc_blocked_total": fcb,
            "done": r.get("completed_txns"),
            "expected": r.get("expected_txns"),
        }
        fc_rows.append(rec)
    # prefer the dedicated os dumps
    os_only = [r for r in rows if r.get("label") and "_os" in str(r.get("label"))]
    if not os_only:
        os_only = [r for r in rows if r.get("outstanding") in (16, 128, 512)
                   and not r.get("dest_shuffle")]
    print("os jobs", len(os_only))
    for r in os_only:
        print(f"  os={r.get('outstanding')} {r.get('baseline'):12} {ckey(r):16} "
              f"ms={r.get('makespan_ns')} fc={r.get('fc_blocked_total')} "
              f"done={r.get('completed_txns')}/{r.get('expected_txns')}")
    if fc_rows:
        with (TABLES / "outstanding_fc.csv").open("w", newline="") as fh:
            w = csv.DictWriter(fh, fieldnames=list(fc_rows[0].keys()))
            w.writeheader()
            w.writerows(fc_rows)

    # starvation pooling
    print("\n## starvation mean-then-ratio (lib_all_on + none + sub_rr)")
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
        summaries.append(s)

    pool_rows = []
    for arm in ("none", "sub_rr", "lib_all_on"):
        sums = [s for s in summaries if s.get("baseline") == arm]
        for pool in ("uniform", "all_inference"):
            for direction in ("cc", "cw", "sum"):
                for roles in (("aic",), ("ha",), ("dio",)):
                    recs = pool_gradients(sums, pool=pool, direction=direction, roles=roles)
                    for rec in recs:
                        rec["arm"] = arm
                        pool_rows.append(rec)
    if pool_rows:
        with (TABLES / "inject_wait_pooled.csv").open("w", newline="") as fh:
            w = csv.DictWriter(fh, fieldnames=list(pool_rows[0].keys()))
            w.writeheader()
            w.writerows(pool_rows)

    print("\n### lib_all_on downstream? (mean-then-ratio; starve if last>=0.05 and ratio>=1.2)")
    for rec in pool_rows:
        if rec["arm"] != "lib_all_on":
            continue
        if rec["channel"] not in ("req", "dat"):
            continue
        print(
            f"  {rec['roles']:3} {rec['pool']:14} {rec['channel']} r{rec['ring']} "
            f"{rec['direction']:3} first={rec['mean_first']} last={rec['mean_last']} "
            f"l/f={rec['last_over_first']} starve={rec['starve_last_gt_first']} "
            f"n={rec['n_finite']} inf={rec['n_inf']} 00={rec['n_zero_over_zero']}"
        )

    print("\n=== END ===")


if __name__ == "__main__":
    raise SystemExit(main())
