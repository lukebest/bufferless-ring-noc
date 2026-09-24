#!/usr/bin/env python3
"""Byte-compare soc_sim outputs. Any differing byte is a failure.

Compares summary.json, events.csv, cc_stats.csv, dbid_stats.csv, and the
occupancy / group samples (cycles.csv, ring_occ.csv, group_progress.csv,
group_summary.csv), plus the other deterministic result tables. Skips logs,
run.json, and timing sidecars, which record the command line or the build path.
"""
import argparse
import filecmp
import sys
from pathlib import Path

RESULT_FILES = (
    "summary.json",
    "sample_paths.json",
    "out/events.csv",
    "out/cc_stats.csv",
    "out/dbid_stats.csv",
    "out/cycles.csv",
    "out/ring_occ.csv",
    "out/group_progress.csv",
    "out/group_summary.csv",
    "out/rank_summary.csv",
    "out/phase_summary.csv",
    "out/ha_counts.csv",
    "out/dio_counts.csv",
    "out/aic_counts.csv",
    "out/routes.csv",
    "out/return_routes.csv",
    "out/return_routes_summary.txt",
    "out/top_routes.csv",
    "out/core_ring_counts.csv",
    "out/core_ring_summary.csv",
    "out/die_ring_summary.csv",
    "out/debug_hold.txt",
    "out/heartbeat.txt",
)


def stage_dirs(root: Path):
    root = root.resolve()
    if (root / "summary.json").exists():
        return {".": root}
    found = {}
    direct = root / "C"
    if (direct / "summary.json").exists():
        found["."] = direct
    for child in sorted(root.iterdir()):
        stage = child / "C"
        if child.is_dir() and (stage / "summary.json").exists():
            found[child.name] = stage
    if not found:
        raise SystemExit("no summary.json under " + str(root))
    return found


def compare_pair(left: Path, right: Path):
    mismatches = []
    for rel in RESULT_FILES:
        a = left / rel
        b = right / rel
        if not a.exists() and not b.exists():
            continue
        if not a.exists() or not b.exists():
            mismatches.append(rel + " missing on one side")
            continue
        if not filecmp.cmp(a, b, shallow=False):
            mismatches.append(rel)
    return mismatches


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("reference", type=Path)
    parser.add_argument("candidate", type=Path)
    args = parser.parse_args()
    ref = stage_dirs(args.reference)
    cand = stage_dirs(args.candidate)
    names = sorted(set(ref) | set(cand))
    failed = False
    for name in names:
        if name not in ref or name not in cand:
            print("MISSING case " + name)
            failed = True
            continue
        bad = compare_pair(ref[name], cand[name])
        if bad:
            failed = True
            print("DIFF " + name + ": " + ", ".join(bad))
        else:
            print("OK " + name)
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
