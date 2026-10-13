#!/usr/bin/env python3
"""Generate the visualizer's demo traces.

Each demo is a stage-C run with --viz, then viz_export.py packs it into
viz/public/traces/. Closed-loop runs stop when the traffic completes, so
--cycles is only a cap.

--reexport skips the simulation and only re-runs viz_export.py on the existing
out/viz_demos/<name>/C recordings (use it after a layout or schema change; the
3D layout comes from the topology drawings under docs/).
"""
import argparse
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
RUN = ROOT / "tests" / "soc_sim" / "run_soc.py"
EXPORT = ROOT / "tests" / "soc_sim" / "viz_export.py"
OUT = ROOT / "viz" / "public" / "traces"

DEMOS = [
    {
        "name": "uniform_read",
        "label": "Uniform read · 12 top",
        "thin_stride": 32,
        "label_args": ["--op", "read", "--traffic-pattern", "uniform",
                       "--top-dies", "12", "--viz-window-ns", "0:1500", "--viz-txn-stride", "32"],
    },
    {
        "name": "uniform_write",
        "label": "Uniform write",
        "thin_stride": 32,
        "label_args": ["--op", "write", "--traffic-pattern", "uniform",
                       "--top-dies", "12", "--viz-window-ns", "0:1500", "--viz-txn-stride", "32"],
    },
    {
        "name": "hotspot",
        "label": "Hotspot 50% → partition 0",
        "thin_stride": 32,
        "label_args": ["--op", "read", "--traffic-pattern", "uniform",
                       "--top-dies", "12", "--hotspot-frac", "0.5", "--hotspot-partition", "0",
                       "--viz-window-ns", "0:1500", "--viz-txn-stride", "32"],
    },
    {
        "name": "allreduce",
        "label": "Allreduce",
        "thin_stride": 16,
        "label_args": ["--op", "read", "--traffic-pattern", "allreduce",
                       "--top-dies", "12", "--viz-window-ns", "0:1500", "--viz-txn-stride", "16"],
    },
    {
        "name": "flowctl_on",
        "label": "Flow control on",
        "thin_stride": 32,
        "label_args": ["--op", "read", "--traffic-pattern", "uniform",
                       "--top-dies", "12", "--flow-control", "on",
                       "--viz-window-ns", "0:1500", "--viz-txn-stride", "32"],
    },
    {
        "name": "small_2top",
        "label": "Small: 2 top dies",
        "thin_stride": 16,
        "label_args": ["--op", "read", "--traffic-pattern", "uniform",
                       "--top-dies", "2", "--viz-window-ns", "0:0", "--viz-txn-stride", "16"],
    },
]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--only", action="append", default=[], help="demo name; repeatable")
    parser.add_argument("--cycles", type=int, default=200000)
    parser.add_argument("--heat-ticks", type=int, default=100)
    parser.add_argument("--jobs", type=int, default=8)
    parser.add_argument("--reexport", action="store_true",
                        help="skip the simulation; re-run viz_export.py on out/viz_demos/<name>/C")
    args = parser.parse_args()
    wanted = set(args.only)
    unknown = wanted - {d["name"] for d in DEMOS}
    if unknown:
        parser.error("unknown demo " + ", ".join(sorted(unknown)))
    OUT.mkdir(parents=True, exist_ok=True)
    for demo in DEMOS:
        if wanted and demo["name"] not in wanted:
            continue
        output = ROOT / "out" / "viz_demos" / demo["name"]
        if args.reexport:
            stage = output / "C"
            if not (stage / "out" / "viz_topology.json").exists():
                print("missing recording " + str(stage) + " (run without --reexport first)", file=sys.stderr)
                return 1
            cmd = [sys.executable, str(EXPORT), "--stage-dir", str(stage), "--name", demo["name"],
                   "--out", str(OUT), "--thin-stride", str(demo["thin_stride"]), "--label", demo["label"]]
            print(" ".join(cmd), flush=True)
            if subprocess.call(cmd, cwd=ROOT):
                return 1
            size = (OUT / (demo["name"] + ".bin")).stat().st_size / 1e6
            print("%s.bin: %.2f MB" % (demo["name"], size), flush=True)
            if size >= 20:
                print("error: %s.bin is %.1f MB (>= 20 MB); raise thin_stride" % (demo["name"], size), file=sys.stderr)
                return 1
            continue
        cmd = [
            sys.executable, str(RUN), "--no-sanitize", "--stages", "C",
            "--cycles", str(args.cycles), "--jobs", str(args.jobs),
            "--viz", "--viz-heat-ticks", str(args.heat_ticks),
            "--viz-name", demo["name"], "--viz-out", str(OUT),
            "--output", str(output),
            *demo["label_args"],
        ]
        print(" ".join(cmd), flush=True)
        if subprocess.call(cmd, cwd=ROOT):
            return 1
        # the simulator's own export names the demo from its run parameters; give it the nice label
        if (output / "C" / "out" / "viz_topology.json").exists():
            if subprocess.call([sys.executable, str(EXPORT), "--stage-dir", str(output / "C"), "--name", demo["name"],
                                "--out", str(OUT), "--thin-stride", str(demo["thin_stride"]), "--label", demo["label"]], cwd=ROOT):
                return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
