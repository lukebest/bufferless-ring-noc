#!/usr/bin/env python3
"""Committed pooling for inject-wait gradients (r2 wrap-up).

Pool rule: **mean-then-ratio**, per die and per ring.
    R_cw = mean(downstream) / mean(upstream) with downstream = last (high CS)
    R_cc = mean(downstream) / mean(upstream) with downstream = first (low CS)

Library direction (verified TNetwork.cpp:83-106):
    Node_list is 0..N-1 in CS order.
    CC neighbour = previous node (lower CS); CW neighbour = next node (higher CS).
    So cw = toward higher CS, downstream = last.
       cc = toward lower CS, downstream = first.

3DIO is exported as two halves: dio_top (top-die 0x50-0x57) and
dio_bot (bottom-die 0x100+). They are never in the same pool.

Old mixed-pool finding '3DIO Dat H r0 cw 1.785' (raw-as-CS, top+bottom
folded, last/first on both dirs) maps to:
    dio_top Dat ring0 cw   (unmixed was 1.450; library dir unchanged for cw)
    dio_bot Dat H-ring0 cw (contaminant; physical CS, not raw)
See OLD_3DIO_1785_MAP.

Starvation line (audit r2 §2.1; all four required):
    S0  one die and one ring; both ends finite
    S1  R − 3·SE > 1.10 and R_s > 1 in ≥7/8 seeds (SE = seed bootstrap 5000)
    S2  downstream ≥ 1.0 blocked cycle/injection
    S3  downstream − upstream ≥ 0.5
S3 in the user wrap-up is the Δ clause of audit S2; kept as its own flag.
"""
from __future__ import annotations

import argparse
import csv
import json
import math
import random
import statistics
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
    "ring_allreduce", "ring_reducescatter", "ring_allgather", "hier_allreduce",
}
NON_SINGLE = {
    "ring_allreduce", "ring_reducescatter", "ring_allgather", "hier_allreduce",
}
SINGLE_ROOT = {
    "tp_allreduce", "tp_allgather", "tp_reducescatter",
}

# Audit §2.1: 有效 ⇔ |1−r| > T_c, T_c = max(3·ε_c, 2%).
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

# TNetwork.cpp:83-106 — CC = previous node, CW = next node on Node_list.
LIB_DIR = {
    "cw": "toward higher CS; downstream = last",
    "cc": "toward lower CS; downstream = first",
}

OLD_3DIO_1785_MAP = (
    "old '3DIO Dat H r0 cw 1.785' (mixed top+bottom, raw-as-CS, last/first) "
    "→ dio_top Dat ring0 cw (unmixed 1.450; library cw still last/first) "
    "+ dio_bot Dat H-ring0 cw (contaminant). "
    "cc on that mixed row was last/first (flipped); library cc is first/last."
)

N_BOOT = 5000
BOOT_SEED = 20260903
S1_FLOOR = 1.10
S2_DOWN = 1.0
S3_DELTA = 0.5
S1_SEEDS = 7


def mean(xs):
    xs = [x for x in xs if x is not None and math.isfinite(x)]
    return sum(xs) / len(xs) if xs else None


def ckey(r):
    lab = r.get("label") or ""
    if lab.endswith("_large") or "_large_" in lab:
        return r["class"] + "_large"
    if lab.endswith("_small") or "_small_" in lab:
        return r["class"] + "_small"
    return r["class"]


def load_results(paths):
    rows, seen = [], set()
    for p in paths:
        data = json.loads(Path(p).read_text())
        for r in data.get("results") or []:
            key = (r.get("baseline"), ckey(r), r.get("seed"), r.get("label"),
                   r.get("outstanding"), r.get("dest_shuffle"),
                   r.get("top_3dio_place"))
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


def half_means(cs_ids, waits):
    """Low-CS half and high-CS half. Odd count: drop the middle CS."""
    pairs = [(c, w) for c, w in zip(cs_ids or [], waits or [])
             if w is not None and math.isfinite(w)]
    if len(pairs) < 2:
        return None, None
    pairs.sort()
    n = len(pairs)
    mid = n // 2
    if n % 2 == 1:
        lo = [w for _, w in pairs[:mid]]
        hi = [w for _, w in pairs[mid + 1:]]
    else:
        lo = [w for _, w in pairs[:mid]]
        hi = [w for _, w in pairs[mid:]]
    return mean(lo), mean(hi)


def oriented(g, direction, metric="end"):
    """Return (upstream, downstream) using library CC/CW.

    metric='end': first CS / last CS.
    metric='half': low-CS half / high-CS half.
    """
    if direction == "cw":
        if metric == "half":
            lo, hi = half_means(g.get("cs_order"), g.get("wait"))
            return lo, hi
        return g.get("first_wait"), g.get("last_wait")
    if direction == "cc":
        if metric == "half":
            lo, hi = half_means(g.get("cs_order"), g.get("wait"))
            return hi, lo
        return g.get("last_wait"), g.get("first_wait")
    return None, None


def _ratio(up, down):
    if up is None or down is None:
        return None
    if up > 0:
        return down / up
    if down > 0:
        return math.inf
    return 0.0


def bootstrap_se(seed_pairs, n_boot=N_BOOT, rng_seed=BOOT_SEED):
    """SE of mean-then-ratio by resampling seeds. seed_pairs: {seed: [(up,down),...]}."""
    seeds = [s for s, xs in seed_pairs.items() if xs]
    if len(seeds) < 2:
        return None, None, None
    rng = random.Random(rng_seed)
    rs = []
    for _ in range(n_boot):
        draw = [rng.choice(seeds) for _ in seeds]
        ups, downs = [], []
        for s in draw:
            for u, d in seed_pairs[s]:
                ups.append(u)
                downs.append(d)
        mu, md = mean(ups), mean(downs)
        r = _ratio(mu, md)
        if r is not None and math.isfinite(r):
            rs.append(r)
    if len(rs) < 2:
        return None, None, None
    se = statistics.pstdev(rs)
    lo = statistics.quantiles(rs, n=40)[0]  # 2.5%
    hi = statistics.quantiles(rs, n=40)[-1]  # 97.5%
    return se, lo, hi


def t_ci(xs):
    """t-distribution 95% CI of the mean. n=8 → df=7, t=2.365."""
    xs = [x for x in xs if x is not None and math.isfinite(x)]
    if not xs:
        return None, None, None
    m = statistics.mean(xs)
    if len(xs) < 2:
        return m, None, None
    sd = statistics.stdev(xs)
    tcrit = {1: 12.706, 2: 4.303, 3: 3.182, 4: 2.776, 5: 2.571,
             6: 2.447, 7: 2.365, 8: 2.306, 9: 2.262}
    t = tcrit.get(len(xs) - 1, 1.96)
    half = t * sd / math.sqrt(len(xs))
    return m, m - half, m + half


def pool_gradients(summaries, *, pool="all_inference", direction="cw",
                   roles=("aic",), dedupe_kv_weight=False, metric="end"):
    """Mean-then-ratio over (class, seed) samples, keyed by die×ring.

    direction: 'cc' | 'cw'  (sum has no single downstream; skipped for starve)
    roles: aic / ha / dio_top / dio_bot / dio
    metric: 'end' | 'half'
    """
    samples = defaultdict(list)  # (channel, die, ring) -> list of rec
    for s in summaries:
        cls = s.get("class")
        if pool == "uniform" and cls not in UNIFORM:
            continue
        if pool == "all_inference" and cls not in INFER:
            continue
        if dedupe_kv_weight and cls == "weight_reread":
            continue
        for g in s.get("gradients") or []:
            role = g.get("role")
            if role not in roles:
                continue
            if g.get("direction") != direction:
                continue
            if g.get("end_class") != "finite":
                continue
            up, down = oriented(g, direction, metric=metric)
            if up is None or down is None:
                continue
            rec = dict(g)
            rec["upstream"] = up
            rec["downstream"] = down
            rec["class"] = cls
            rec["seed"] = s.get("seed")
            rec["baseline"] = s.get("baseline")
            samples[(g["channel"], int(g["die"]), int(g["ring"]))].append(rec)

    out = []
    for (ch, die, ring), xs in sorted(samples.items()):
        ups = [float(x["upstream"]) for x in xs]
        downs = [float(x["downstream"]) for x in xs]
        mu, md = mean(ups), mean(downs)
        ratio = _ratio(mu, md)
        seed_pairs = defaultdict(list)
        for x in xs:
            seed_pairs[x.get("seed")].append((float(x["upstream"]),
                                              float(x["downstream"])))
        se, ci_lo, ci_hi = bootstrap_se(seed_pairs)
        seed_rs = []
        for seed, pairs in sorted(seed_pairs.items()):
            su = mean([p[0] for p in pairs])
            sdn = mean([p[1] for p in pairs])
            rs = _ratio(su, sdn)
            if rs is not None and math.isfinite(rs):
                seed_rs.append(rs)
        n_gt1 = sum(1 for r in seed_rs if r > 1)
        r_minus_3se = None
        if ratio is not None and math.isfinite(ratio) and se is not None:
            r_minus_3se = ratio - 3.0 * se
        s0 = True  # this key is already one die × one ring; both ends finite
        s1 = bool(
            ratio is not None and math.isfinite(ratio)
            and r_minus_3se is not None and r_minus_3se > S1_FLOOR
            and n_gt1 >= S1_SEEDS
        )
        s2 = bool(md is not None and md >= S2_DOWN)
        s3 = bool(md is not None and mu is not None and (md - mu) >= S3_DELTA)
        starve = bool(s0 and s1 and s2 and s3)
        dkind = xs[0].get("die_kind") or iw.die_kind(die)
        out.append({
            "pool": pool, "channel": ch, "die": die, "die_kind": dkind,
            "ring": ring, "direction": direction, "metric": metric,
            "roles": ",".join(roles),
            "n_samples": len(xs), "n_finite": len(xs),
            "n_inf": 0, "n_zero_over_zero": 0,
            "n_seeds": len(seed_rs),
            "mean_upstream": None if mu is None else round(mu, 6),
            "mean_downstream": None if md is None else round(md, 6),
            "mean_first": None if mu is None else round(mu, 6),
            "mean_last": None if md is None else round(md, 6),
            "R": (
                None if ratio is None else
                ("inf" if ratio == math.inf else round(ratio, 6))
            ),
            "last_over_first": (
                None if ratio is None else
                ("inf" if ratio == math.inf else round(ratio, 6))
            ),
            "R_minus_3SE": None if r_minus_3se is None else round(r_minus_3se, 6),
            "SE": None if se is None else round(se, 6),
            "R_ci95_lo": None if ci_lo is None else round(ci_lo, 6),
            "R_ci95_hi": None if ci_hi is None else round(ci_hi, 6),
            "seeds_R_gt1": n_gt1,
            "seed_R_min": None if not seed_rs else round(min(seed_rs), 6),
            "seed_R_max": None if not seed_rs else round(max(seed_rs), 6),
            "S0": s0, "S1": s1, "S2": s2, "S3": s3,
            "starve": starve,
            "lib_dir": LIB_DIR.get(direction, ""),
            "note": (
                "mean-then-ratio; per die×ring; library dir; "
                "∞ and 0/0 dropped; both ends required"
            ),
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
    print("LIB_DIR:", LIB_DIR)
    print("OLD_3DIO_1785_MAP:", OLD_3DIO_1785_MAP)
    print("loaded", len(rows), "result rows")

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
        summary["top_3dio_place"] = r.get("top_3dio_place")
        summary["outstanding"] = r.get("outstanding")
        by_arm[(r.get("baseline"), r.get("top_3dio_place"),
                r.get("outstanding"))].append(summary)

    pool_rows = []
    for (arm, place, os_), sums in sorted(by_arm.items(), key=lambda x: str(x[0])):
        for pool in ("uniform", "all_inference"):
            for direction in ("cc", "cw"):
                for roles in (("aic",), ("ha",), ("dio_top",), ("dio_bot")):
                    for metric in ("end", "half"):
                        recs = pool_gradients(
                            sums, pool=pool, direction=direction, roles=roles,
                            dedupe_kv_weight=args.dedupe_kv_weight,
                            metric=metric)
                        for rec in recs:
                            rec["arm"] = arm
                            rec["top_3dio_place"] = place
                            rec["outstanding"] = os_
                            pool_rows.append(rec)

    path = args.out / "inject_wait_pooled.csv"
    if pool_rows:
        with path.open("w", newline="") as fh:
            w = csv.DictWriter(fh, fieldnames=list(pool_rows[0].keys()))
            w.writeheader()
            w.writerows(pool_rows)
        print("wrote", path, "rows", len(pool_rows))

    starve_path = args.out / "lib_all_on_starvation.csv"
    starve_rows = [r for r in pool_rows if r.get("starve")]
    if starve_rows:
        with starve_path.open("w", newline="") as fh:
            w = csv.DictWriter(fh, fieldnames=list(starve_rows[0].keys()))
            w.writeheader()
            w.writerows(starve_rows)
        print("wrote", starve_path, "rows", len(starve_rows))

    print("\n## starve line (S0∧S1∧S2∧S3); library dir; per die×ring")
    for rec in pool_rows:
        if rec.get("channel") not in ("req", "dat"):
            continue
        if rec.get("starve") or (
                rec.get("roles") == "dio_top" and rec.get("channel") == "dat"
                and rec.get("ring") == 0 and rec.get("direction") == "cc"):
            print(
                f"  starve={rec['starve']} {rec['arm']} os={rec['outstanding']} "
                f"{rec['top_3dio_place']} {rec['roles']} die{rec['die']} "
                f"{rec['die_kind']} r{rec['ring']} {rec['channel']} "
                f"{rec['direction']} {rec['metric']} "
                f"up={rec['mean_upstream']} down={rec['mean_downstream']} "
                f"R={rec['R']} R-3SE={rec['R_minus_3SE']} "
                f"seeds={rec['seeds_R_gt1']}/{rec['n_seeds']} "
                f"S0={rec['S0']} S1={rec['S1']} S2={rec['S2']} S3={rec['S3']}"
            )


if __name__ == "__main__":
    raise SystemExit(main())
