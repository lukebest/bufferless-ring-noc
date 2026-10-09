#!/usr/bin/env python3
"""Injection-wait vs hop-from-root and vs ring position.

AIC rank → CS (ring0 even ports / ring1 odd ports):
    rank%10 → CS [0, 2, 4, 6, 8, 11, 13, 15, 17, 19]
    rank 0-9 = die1; 10-19 = die2.
Source: gen_config.py aic_map / noc_setup.md:123-124 / soc.cpp program_traffic.

Hop on the 21-CS physical ring: min clockwise / counterclockwise CS distance
from the root's CS. Cross-die ranks are tagged cross_die=1 (3DIO hop, not a
ring hop). Ring collectives also report program-rank position (H-RING-NEIGHBOR-RANK).
"""
from __future__ import annotations

import argparse
import csv
import json
import math
from collections import defaultdict
from pathlib import Path

import inject_wait as iw

AIC_CS = (0, 2, 4, 6, 8, 11, 13, 15, 17, 19)
TOP_CS = 21


def rank_cs(rank: int) -> int:
    return AIC_CS[int(rank) % 10]


def rank_die(rank: int) -> int:
    return 1 if int(rank) < 10 else 2


def ring_hop(src_cs: int, dst_cs: int) -> int:
    d = abs(int(src_cs) - int(dst_cs)) % TOP_CS
    return min(d, TOP_CS - d)


def aic_wait_by_cs(run_dir: Path) -> dict:
    """(die, ring, cs, channel_name, dir) -> wait."""
    s = iw.analyze_run(Path(run_dir), write=False)
    out = {}
    for row in s.get("rows") or []:
        if row.get("role") != "aic":
            continue
        die, ring, cs = row["die"], row["ring"], row["cs"]
        ch = row["channel_name"]
        out[(die, ring, cs, ch, "cc")] = row.get("wait_cc")
        out[(die, ring, cs, ch, "cw")] = row.get("wait_cw")
    return out


def profile_run(run_dir: Path, *, root: int = 0, pattern: str = "") -> list:
    waits = aic_wait_by_cs(run_dir)
    root_cs = rank_cs(root)
    root_die = rank_die(root)
    rows = []
    for rank in range(20):
        cs = rank_cs(rank)
        die = rank_die(rank)
        hop = ring_hop(root_cs, cs)
        cross = int(die != root_die)
        pos = rank  # program-rank position on the communicator ring
        for ring in (0, 1):
            for ch in ("req", "dat"):
                for direction in ("cc", "cw"):
                    w = waits.get((die, ring, cs, ch, direction))
                    rows.append({
                        "rank": rank, "die": die, "ring": ring, "cs": cs,
                        "channel": ch, "direction": direction,
                        "root": root, "root_cs": root_cs,
                        "hop_from_root": hop,
                        "cross_die": cross,
                        "ring_position": pos,
                        "wait": None if w is None else round(float(w), 6),
                        "pattern": pattern,
                    })
    return rows


def mean(xs):
    xs = [x for x in xs if x is not None and math.isfinite(x)]
    return sum(xs) / len(xs) if xs else None


def aggregate(rows, key_fields):
    buckets = defaultdict(list)
    for r in rows:
        key = tuple(r[k] for k in key_fields)
        if r.get("wait") is not None:
            buckets[key].append(float(r["wait"]))
    out = []
    for key, xs in sorted(buckets.items()):
        rec = dict(zip(key_fields, key))
        rec["n"] = len(xs)
        rec["mean_wait"] = None if not xs else round(mean(xs), 6)
        rec["min_wait"] = None if not xs else round(min(xs), 6)
        rec["max_wait"] = None if not xs else round(max(xs), 6)
        out.append(rec)
    return out


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run_dir", type=Path)
    parser.add_argument("--root", type=int, default=0)
    parser.add_argument("--pattern", default="")
    args = parser.parse_args()
    rows = profile_run(args.run_dir, root=args.root, pattern=args.pattern)
    w = csv.DictWriter(sys_stdout(), fieldnames=list(rows[0].keys()))
    w.writeheader()
    w.writerows(rows)


def sys_stdout():
    import sys
    return sys.stdout


if __name__ == "__main__":
    main()
