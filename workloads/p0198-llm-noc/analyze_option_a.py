#!/usr/bin/env python3
"""Option-A verdicts: S0–S3 starvation + wait vs hop / ring position."""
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
import hop_wait as hw  # noqa: E402
import inject_wait as iw  # noqa: E402
from pool import (  # noqa: E402
    INFER, NON_SINGLE, SINGLE_ROOT, ckey, pool_gradients,
)


def load_jsons(paths):
    rows, seen = [], set()
    for p in paths:
        if not Path(p).exists():
            continue
        data = json.loads(Path(p).read_text())
        for r in data.get("results") or []:
            key = (r.get("label"), r.get("seed"), r.get("baseline"),
                   r.get("top_3dio_place"), r.get("collective_root"),
                   r.get("traffic_pattern"))
            if key in seen:
                continue
            seen.add(key)
            rows.append(r)
    return rows


def write_csv(path, rows):
    if not rows:
        print("no rows for", path)
        return
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)
    print("wrote", path, "rows", len(rows))


def hang_state(run_dir: Path) -> dict:
    summary = Path(run_dir) / "C" / "summary.json"
    if not summary.exists():
        return {}
    data = json.loads(summary.read_text())
    traffic = data.get("traffic") or {}
    cores = data.get("hang_cores") or []
    inflight = data.get("inflight_txns") or []
    waiting = [c for c in cores if c.get("inflight") or c.get("write_q")
               or (c.get("phase_cursor", 0) < c.get("plan_this_phase", 0))]
    return {
        "ticks": data.get("ticks"),
        "abort": data.get("abort_note"),
        "done": traffic.get("done"),
        "expected": traffic.get("expected_txns"),
        "phase_reached": traffic.get("phase_reached"),
        "phases": traffic.get("phases"),
        "blocked": traffic.get("blocked"),
        "n_waiting_ranks": len(waiting),
        "waiting_ranks": [c.get("rank") for c in waiting[:20]],
        "n_inflight_txns": len(inflight),
        "inflight_sample": inflight[:8],
        "waiting_sample": waiting[:8],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("smoke_json", nargs="+", type=Path)
    parser.add_argument("--out", type=Path, default=HERE / "tables")
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    rows = load_jsons(args.smoke_json)
    print("loaded", len(rows), "result rows")

    complete_rows = []
    for r in rows:
        done = r.get("completed_txns")
        exp = r.get("expected_txns")
        complete_rows.append({
            "class": ckey(r),
            "pattern": r.get("traffic_pattern"),
            "baseline": r.get("baseline"),
            "place": r.get("top_3dio_place"),
            "root": r.get("collective_root"),
            "lat": r.get("top_link_latency"),
            "seed": r.get("seed"),
            "done": done,
            "expected": exp,
            "complete": bool(exp and done == exp),
            "collapsed": r.get("collapsed_smoke"),
            "makespan_ns": r.get("makespan_ns"),
            "label": r.get("label"),
            "output": r.get("output"),
        })
    write_csv(args.out / "option_a_completion.csv", complete_rows)

    # --- starvation ---
    print("\n## starvation line (S0∧S1∧S2∧S3)")
    summaries = []
    hop_rows = []
    for r in rows:
        if not r.get("dest_shuffle") or not r.get("output"):
            continue
        if int(r.get("outstanding") or 0) != 512:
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
        s["collective_root"] = r.get("collective_root")
        s["traffic_pattern"] = r.get("traffic_pattern")
        summaries.append(s)
        try:
            recs = hw.profile_run(
                Path(r["output"]),
                root=int(r.get("collective_root") or 0),
                pattern=str(r.get("traffic_pattern") or ""),
            )
            for rec in recs:
                rec["class"] = ckey(r)
                rec["baseline"] = r.get("baseline")
                rec["place"] = r.get("top_3dio_place")
                rec["seed"] = r.get("seed")
            hop_rows.extend(recs)
        except Exception as exc:
            print("hop skip", r.get("label"), exc)

    pool_rows = []
    groups = defaultdict(list)
    for s in summaries:
        family = "non_single" if ckey(s) in NON_SINGLE else (
            "single_root" if ckey(s) in SINGLE_ROOT else "other")
        groups[(s.get("baseline"), s.get("top_3dio_place"),
                family, s.get("collective_root"))].append(s)
    for (arm, place, family, root), sums in sorted(groups.items(),
                                                    key=lambda x: str(x[0])):
        for direction in ("cc", "cw"):
            for roles in (("aic",), ("dio_top",), ("dio_bot")):
                for metric in ("end", "half"):
                    recs = pool_gradients(
                        sums, pool="all_inference", direction=direction,
                        roles=roles, metric=metric)
                    for rec in recs:
                        rec["arm"] = arm
                        rec["top_3dio_place"] = place
                        rec["family"] = family
                        rec["root"] = root
                        pool_rows.append(rec)
    write_csv(args.out / "option_a_starvation.csv", pool_rows)

    print("\n### starve hits + main-answer candidates")
    for rec in pool_rows:
        if rec.get("channel") != "dat":
            continue
        if rec.get("roles") not in ("aic", "dio_top"):
            continue
        if rec.get("arm") != "lib_all_on":
            continue
        if rec.get("family") != "non_single":
            if not rec.get("starve"):
                continue
        print(
            f"  starve={rec['starve']} {rec['family']} {rec['top_3dio_place']} "
            f"root={rec['root']} {rec['roles']} die{rec['die']} r{rec['ring']} "
            f"{rec['channel']} {rec['direction']} {rec['metric']} "
            f"up={rec['mean_upstream']} down={rec['mean_downstream']} "
            f"R={rec['R']} R-3SE={rec['R_minus_3SE']} "
            f"seeds={rec['seeds_R_gt1']}/{rec['n_seeds']} "
            f"S0={rec['S0']} S1={rec['S1']} S2={rec['S2']} S3={rec['S3']}"
        )

    # hop / ring-position profiles (Dat, AIC)
    dat = [r for r in hop_rows if r.get("channel") == "dat" and r.get("wait") is not None]
    for r in dat:
        r.setdefault("class", "")
        r.setdefault("baseline", "")
        r.setdefault("place", "")
        r.setdefault("seed", "")
    hop_agg = hw.aggregate(
        dat,
        ("class", "baseline", "place", "pattern", "root", "hop_from_root",
         "cross_die", "direction", "ring", "channel"),
    )
    pos_agg = hw.aggregate(
        dat,
        ("class", "baseline", "place", "pattern", "ring_position",
         "direction", "ring", "channel"),
    )
    write_csv(args.out / "option_a_wait_vs_hop.csv", hop_agg)
    write_csv(args.out / "option_a_wait_vs_ringpos.csv", pos_agg)

    # hang snapshots for incomplete jobs
    hangs = []
    for r in complete_rows:
        if r.get("complete") or not r.get("output"):
            continue
        snap = hang_state(r["output"])
        hangs.append({**{k: r[k] for k in (
            "class", "pattern", "baseline", "place", "root", "lat",
            "seed", "label", "output")}, **{
                k: snap.get(k) for k in (
                    "ticks", "abort", "done", "expected", "phase_reached",
                    "phases", "blocked", "n_waiting_ranks", "waiting_ranks",
                    "n_inflight_txns")}})
    write_csv(args.out / "option_a_hangs.csv", hangs)
    print("\n=== END ===")


if __name__ == "__main__":
    raise SystemExit(main())
