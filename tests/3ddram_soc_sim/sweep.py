#!/usr/bin/env python3
"""Resumable open-loop and closed-loop matrix for the 6H8V 3D-DRAM study."""
import json
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
ART = REPO / "artifacts/3ddram_soc_sim"
RUNS = ART / "runs"
PROBS = [0.05, 0.10, 0.20, 0.35, 0.50, 0.75, 1.00]
SCHEMES = ("doc", "dist", "hybrid")


def run(cmd, allow=(0,)):
    print(" ".join(str(c) for c in cmd), flush=True)
    code = subprocess.call(cmd, cwd=str(REPO))
    if code not in allow:
        raise RuntimeError(f"exit {code}: {cmd}")
    return code


def ensure_configs():
    # One build, then a probe per scheme so XY special routes are in manyring.csv.
    for scheme in SCHEMES:
        cfg = ART / "cfg" / scheme
        out = RUNS / f"probe_{scheme}"
        run([sys.executable, str(HERE / "run_3ddram.py"), "--jobs", "8", "--mode", "probe",
             "--scheme", scheme, "--config", str(cfg), "--output", str(out)])
    build_dirs = list((ART / "build").glob("*/3ddram_soc_sim"))
    if not build_dirs:
        raise RuntimeError("no simulator binary")
    return max(build_dirs, key=lambda p: p.stat().st_mtime)


def sim(exe, scheme, name, args):
    out = RUNS / name
    summary = out / "summary.json"
    if summary.exists():
        print("skip " + name, flush=True)
        return
    out.mkdir(parents=True, exist_ok=True)
    cfg = ART / "cfg" / scheme
    cmd = [str(exe), "--mode", "sim", "--config", str(cfg), "--output", str(out),
           "--scheme", scheme] + args
    run(cmd, allow=(0, 3))


def main():
    exe = ensure_configs()
    for scheme in SCHEMES:
        for op in ("read", "write"):
            for p in PROBS:
                sim(exe, scheme, f"ol_{scheme}_{op}_p{p:.2f}", [
                    "--op", op, "--open-loop", "--inject-prob", f"{p}",
                    "--warmup", "2000", "--cycles", "10000",
                ])
            sim(exe, scheme, f"cl_{scheme}_{op}_uniform", [
                "--op", op, "--txns", "512", "--window", "32", "--cycles", "200000",
            ])
            for n in (8, 24, 47):
                sim(exe, scheme, f"cl_{scheme}_{op}_hot{n}", [
                    "--op", op, "--traffic", "hotspot", "--hotspot-sources", str(n),
                    "--txns", "512", "--window", "32", "--cycles", "400000",
                ])
    # Hybrid sensitivity on uniform read: epoch, control latency, window.
    for epoch in (8, 32):
        sim(exe, "hybrid", f"sens_epoch{epoch}", [
            "--op", "read", "--txns", "512", "--window", "32", "--epoch", str(epoch),
            "--ctrl-latency", "4", "--cycles", "200000",
        ])
    sim(exe, "hybrid", "sens_lat16", [
        "--op", "read", "--txns", "512", "--window", "32", "--epoch", "16",
        "--ctrl-latency", "16", "--cycles", "200000",
    ])
    for window in (16, 64):
        sim(exe, "hybrid", f"sens_w{window}", [
            "--op", "read", "--txns", "512", "--window", str(window), "--cycles", "200000",
        ])
    rows = []
    for summary in sorted(RUNS.glob("*/summary.json")):
        if summary.parent.name.startswith("probe"):
            continue
        rows.append({"name": summary.parent.name, **json.loads(summary.read_text())})
    (ART / "sweep.json").write_text(json.dumps(rows, indent=2) + "\n")
    print(f"sweep rows {len(rows)}", flush=True)


if __name__ == "__main__":
    main()
