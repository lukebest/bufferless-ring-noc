#!/usr/bin/env python3
"""Committed pooling for inject-wait gradients (sign-off audit §6.1).

Pool rule: **mean-then-ratio**.
    last_over_first = mean(last_wait) / mean(first_wait)
among samples with succ>0 at both ends. Never fold ∞ or 0/0 into that mean.

Wait metric: blocked cycles per successful injection
    wait_dir = inject_fail_<dir> / inject_succ
for dir in {cc, cw}. The summed (cc+cw) figure is a *ratio* of
cycle×direction events per success, labeled `wait_ratio_cc_plus_cw`, not cycles.

p99 is not measured per injection (the dump has no per-attempt distribution).
`cs_mean_second_largest` = the 2nd-largest of the 10 CS means on that ring
(same index as inject_wait.percentile(..., 99) on n=10: i=int(0.99*9)=8).

kv_decode and weight_reread are distinct loads after H-WEIGHT-SMOKE-SCALE;
this script does not alias them. Older identical-command dumps should be
deduped by the caller (pass --dedupe-kv-weight).
"""
from __future__ import annotations

import argparse
import csv
import json
import math
import sys
from collections import defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import inject_wait as iw  # noqa: E402

UNIFORM = {"kv_decode", "weight_reread"}
INFER = {
    "kv_decode", "p2p_act", "weight_reread", "tp_allreduce",
    "tp_allgather", "tp_reducescatter", "moe_alltoall",
    "mix_15_1_large", "mix_15_1_small",
}

# Audit §2.1: 有效 ⇔ |1−r| > T_c, T_c = max(3·ε_c, 2%).
# Quoted measured T from the attached sign-off audit.
AUDIT_T = {
    "kv_decode": 0.106,
    "weight_reread": 0.106,
    "p2p_act": 0.02,
    "tp_allreduce": 0.02,
    "tp_allgather": 0.096,
    "tp_reducescatter": 0.02,
    "moe_alltoall": 0.092,
    "mix_15_1_large": 0.04,
    "mix_15_1_small": 0.02,
}
AUDIT_T_QUOTE = (
    "有效 ⇔ |1 − r| > T_c，T_c = max(3·ε_c, 2%). "
    "ε_c = 该类在 P-os 下比值的最大半幅（kv 再与 P-seed 配对 sd 取大）。 "
    "实测 T：kv 0.106、p2p 0.02、allreduce 0.02、allgather 0.096、"
    "RS 0.02、moe 0.092、mix_L 0.04、mix_S 0.02。"
)


def mean(xs):
    xs = [x for x in xs if x is not None and math.isfinite(x)]
    return sum(xs) / len(xs) if xs else None


def ckey(r):
    lab = r.get("label") or ""
    if lab.endswith("_large"):
        return r["class"] + "_large"
    if lab.endswith("_small"):
        return r["class"] + "_small"
    return r["class"]


def load_results(paths):
    rows, seen = [], set()
    for p in paths:
        data = json.loads(Path(p).read_text())
        for r in data.get("results") or []:
            key = (r.get("baseline"), ckey(r), r.get("seed"), r.get("label"),
                   r.get("outstanding"), r.get("dest_shuffle"))
            if key in seen:
                continue
            seen.add(key)
            rows.append(r)
    return rows


def classify_end(succ, fail):
    succ = int(succ or 0)
    fail = int(fail or 0)
    if succ == 0 and fail == 0:
        return "zero_over_zero"
    if succ == 0 and fail > 0:
        return "inf"
    return "finite"


def pool_gradients(summaries, *, pool="all_inference", direction="sum",
                   roles=("aic",), dedupe_kv_weight=False):
    """Mean-then-ratio over (class, seed, die) samples.

    direction: 'cc' | 'cw' | 'sum'
    Each summary is inject_wait.analyze_run output.
    """
    samples = defaultdict(list)  # (channel, ring) -> list of rec
    for s in summaries:
        cls = s.get("class")
        if pool == "uniform" and cls not in UNIFORM:
            continue
        if pool == "all_inference" and cls not in INFER:
            continue
        if dedupe_kv_weight and cls == "weight_reread":
            continue
        for g in s.get("gradients") or []:
            if g.get("role") not in roles:
                continue
            if g.get("direction") != direction:
                continue
            key = (g["channel"], int(g["ring"]))
            samples[key].append(g)

    out = []
    for (ch, ring), xs in sorted(samples.items()):
        firsts, lasts = [], []
        n_inf = n_00 = n_fin = 0
        for g in xs:
            tag = g.get("end_class") or "finite"
            if tag == "inf":
                n_inf += 1
                continue
            if tag == "zero_over_zero":
                n_00 += 1
                continue
            n_fin += 1
            if g.get("first_wait") is not None:
                firsts.append(float(g["first_wait"]))
            if g.get("last_wait") is not None:
                lasts.append(float(g["last_wait"]))
        mf, ml = mean(firsts), mean(lasts)
        ratio = None
        if mf is not None and ml is not None:
            if mf > 0:
                ratio = ml / mf
            elif ml > 0:
                ratio = math.inf
            else:
                ratio = 0.0
        starve = None
        if ratio is not None and math.isfinite(ratio):
            starve = bool(ml is not None and ml >= 0.05 and ratio >= 1.2)
        out.append({
            "pool": pool, "channel": ch, "ring": ring, "direction": direction,
            "roles": ",".join(roles),
            "n_samples": len(xs), "n_finite": n_fin,
            "n_inf": n_inf, "n_zero_over_zero": n_00,
            "mean_first": None if mf is None else round(mf, 6),
            "mean_last": None if ml is None else round(ml, 6),
            "last_over_first": (
                None if ratio is None else
                ("inf" if ratio == math.inf else round(ratio, 6))
            ),
            "starve_last_gt_first": starve,
            "note": "mean-then-ratio; ∞ and 0/0 not folded into the mean",
        })
    return out


def threshold_call(cls, rel):
    """rel = arm/ref. Quote audit T. + faster, - slower, ~ inside T."""
    t = AUDIT_T.get(cls, 0.02)
    if rel is None or not math.isfinite(rel):
        return "~", t
    delta = abs(1.0 - rel)
    if delta > t:
        return ("+" if rel < 1 else "-"), t
    return "~", t


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("smoke_json", nargs="+", type=Path)
    parser.add_argument("--out", type=Path, default=HERE / "tables")
    parser.add_argument("--dedupe-kv-weight", action="store_true")
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    rows = load_results(args.smoke_json)
    print("AUDIT_T:", AUDIT_T_QUOTE)
    print("loaded", len(rows), "result rows")

    # Re-analyze each run so new dumps get cc/cw + HA/Dio.
    by_arm = defaultdict(list)
    for r in rows:
        out = r.get("output")
        if not out:
            continue
        try:
            summary = iw.analyze_run(Path(out), write=False)
        except Exception as exc:
            print("skip", r.get("label"), exc)
            continue
        summary["class"] = ckey(r)
        summary["baseline"] = r.get("baseline")
        summary["seed"] = r.get("seed")
        by_arm[r.get("baseline")].append(summary)

    pool_rows = []
    for arm, sums in sorted(by_arm.items()):
        for pool in ("uniform", "all_inference"):
            for direction in ("cc", "cw", "sum"):
                for roles in (("aic",), ("ha",), ("dio",), ("aic", "ha")):
                    recs = pool_gradients(
                        sums, pool=pool, direction=direction, roles=roles,
                        dedupe_kv_weight=args.dedupe_kv_weight)
                    for rec in recs:
                        rec["arm"] = arm
                        pool_rows.append(rec)

    path = args.out / "inject_wait_pooled.csv"
    if pool_rows:
        with path.open("w", newline="") as fh:
            w = csv.DictWriter(fh, fieldnames=list(pool_rows[0].keys()))
            w.writeheader()
            w.writerows(pool_rows)
        print("wrote", path, "rows", len(pool_rows))

    # Print lib_all_on vs none, aic, mean-then-ratio, cc/cw/sum.
    print("\n## lib_all_on starvation (mean-then-ratio; ∞/0/0 excluded from mean)")
    for arm in ("none", "lib_all_on", "sub_rr"):
        for rec in pool_rows:
            if rec["arm"] != arm:
                continue
            if rec["roles"] != "aic":
                continue
            if rec["channel"] not in ("req", "dat"):
                continue
            print(f"  {arm:12} {rec['pool']:14} {rec['channel']} r{rec['ring']} "
                  f"{rec['direction']:3} first={rec['mean_first']} last={rec['mean_last']} "
                  f"l/f={rec['last_over_first']} starve={rec['starve_last_gt_first']} "
                  f"n_fin={rec['n_finite']} inf={rec['n_inf']} 0/0={rec['n_zero_over_zero']}")


if __name__ == "__main__":
    raise SystemExit(main())
