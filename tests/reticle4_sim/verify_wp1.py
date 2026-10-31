#!/usr/bin/env python3
"""WP1 verification: V1 parity, V2 isolation, V2b batched, speed.

Prints a PASS/FAIL table and saves artifacts/reticle4_sim/verify/wp1.json.
"""
import json
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
sys.path.insert(0, str(HERE))
import run_r4  # noqa: E402
run_3ddram = run_r4.run_3ddram

VER = REPO / "artifacts/reticle4_sim/verify"
WORK = VER / "wp1_runs"
CYCLES = 5000
SEED = 7
OPEN = ["--open-loop", "--inject-prob", "0.1", "--warmup", "1000"]
CLOSED = ["--txns", "200"]
rows = []


def record(name, ok, detail):
    rows.append({"check": name, "pass": bool(ok), "detail": detail})
    print(f"{'PASS' if ok else 'FAIL'}  {name}  {detail}", flush=True)


def load(path):
    return json.loads(Path(path).read_text())


def run_ref(exe3, name, cfg, args):
    out = WORK / name
    out.mkdir(parents=True, exist_ok=True)
    cmd = [str(exe3), "--mode", "sim", "--config", str(cfg), "--output", str(out), "--scheme", "doc"] + args
    with (out / "stdout.log").open("w") as fh:
        subprocess.call(cmd, cwd=str(out), stdout=fh, stderr=subprocess.STDOUT)
    return load(out / "summary.json")


def run_r4_case(exe, name, cfg, reticles, args, pos=0):
    out = WORK / name
    code, wall, _ = run_r4.run_sim(exe, cfg, out, ["--reticles", reticles, "--pos0", pos] + args)
    return out, wall, code


def main():
    run_3ddram.verify_originals()
    exe = run_r4.build(16)
    exe3 = run_3ddram.build(16, True)
    WORK.mkdir(parents=True, exist_ok=True)
    cfg_plain = WORK / "cfg_plain"
    cfg_d2d1 = WORK / "cfg_d2d_single"
    cfg_d2d4 = WORK / "cfg_d2d4"
    meta_plain = run_r4.generate(cfg_plain, 1, 0, False, 1)
    meta_d2d4 = run_r4.generate(cfg_d2d4, 4, 0, True, 1)
    cfg_ref = WORK / "cfg_ref"
    run_3ddram.generate(cfg_ref, "doc", "thr")
    laps = {k: [v["h_lap"], v["v_lap"]] for k, v in meta_d2d4["per_reticle"].items()}
    # Config byte-identity (modulo the absolute output path baked into manyring.csv).
    same = True
    for f in sorted((cfg_ref / "parameter_3ddram/ring_cfg").iterdir()):
        a = f.read_text().replace(str(cfg_ref), "@")
        b = (cfg_plain / "r0/parameter_3ddram/ring_cfg" / f.name).read_text().replace(str(cfg_plain / "r0"), "@")
        same &= a == b
    record("V0 config d2d-off identical to gen_config.py", same, "all ring_cfg files")
    record("V0 laps with D2D CS", all(v == [52, 60] for v in laps.values()), json.dumps(laps))

    # V1 parity
    cases = []
    for mode, margs in (("closed", CLOSED), ("open", OPEN)):
        for op in ("read", "write"):
            for tr in ("uniform", "hotspot"):
                cases.append((f"{mode}_{op}_{tr}", margs + ["--op", op, "--traffic", tr,
                                                          "--cycles", CYCLES, "--inject-seed", SEED]))

    def v1(case):
        name, args = case
        ref = run_ref(exe3, "v1_ref_" + name, cfg_ref, [str(a) for a in args])
        out, _, _ = run_r4_case(exe, "v1_r4_" + name, cfg_plain, 1, args)
        got = load(out / "r0/summary.json")
        common = sorted(set(ref) & set(got))
        bad = [k for k in common if ref[k] != got[k]]
        return name, len(common), bad, ref, got

    with ThreadPoolExecutor(8) as pool:
        for name, n, bad, ref, got in pool.map(v1, cases):
            detail = f"{n} common fields, avg_lat {ref['avg_latency']:.4f} vs {got['avg_latency']:.4f}, completed {ref['completed']}"
            if bad:
                detail += " MISMATCH " + ",".join(f"{k}:{ref[k]}!={got[k]}" for k in bad)
            record("V1 parity " + name, not bad and n > 20, detail)

    # V2 isolation: 4 reticles with D2D CS vs a single reticle built with the same CS config.
    iso_args = OPEN + ["--op", "read", "--cycles", CYCLES, "--inject-seed", SEED]
    out4, _, _ = run_r4_case(exe, "v2_four", cfg_d2d4, 4, iso_args)
    singles = {}
    for i in range(4):
        singles[i], _, _ = run_r4_case(exe, f"v2_single{i}", cfg_d2d4, 1, iso_args, pos=i)
    for i in range(4):
        a = load(out4 / f"r{i}/summary.json")
        b = load(singles[i] / "r0/summary.json")
        for d in (a, b):
            d.pop("reticle")
        ev = (out4 / f"r{i}/events.csv").read_bytes() == (singles[i] / "r0/events.csv").read_bytes()
        record(f"V2 isolation r{i}", a == b and ev,
               f"summary equal={a == b} events.csv equal={ev} completed {a['completed']} avg_lat {a['avg_latency']:.4f}")

    # V2 D2D-CS present vs absent (single reticle, position 0)
    diff = {}
    for op in ("read", "write"):
        args = OPEN + ["--op", op, "--cycles", CYCLES, "--inject-seed", SEED]
        o_off, _, _ = run_r4_case(exe, f"v2_off_{op}", cfg_plain, 1, args)
        o_on, _, _ = run_r4_case(exe, f"v2_on_{op}", cfg_d2d4, 1, args, pos=0)
        a, b = load(o_off / "r0/summary.json"), load(o_on / "r0/summary.json")
        diff[op] = {k: [a[k], b[k]] for k in ("avg_latency", "p99_latency", "completed", "goodput_GBps")}
        rel = (b["avg_latency"] - a["avg_latency"]) / a["avg_latency"] * 100
        record(f"V2 D2D-CS on vs off ({op}, open p=0.1)", True,
               f"avg_lat {a['avg_latency']:.3f} -> {b['avg_latency']:.3f} ({rel:+.2f}%), completed {a['completed']} -> {b['completed']}")

    # V2b batched vs lockstep, no D2D traffic (same clock and mixed clocks)
    for tag, extra in (("same_clk", []), ("mixed_clk", ["--clk-ratio", "1,0.9,0.8,1"])):
        lock, wl, _ = run_r4_case(exe, f"v2b_lock_{tag}", cfg_d2d4, 4, iso_args + extra)
        bat, wb, _ = run_r4_case(exe, f"v2b_batch_{tag}", cfg_d2d4, 4, iso_args + extra + ["--batch-ns", "1000000"])
        ok = True
        for i in range(4):
            ok &= (lock / f"r{i}/events.csv").read_bytes() == (bat / f"r{i}/events.csv").read_bytes()
            a, b = load(lock / f"r{i}/summary.json"), load(bat / f"r{i}/summary.json")
            ok &= a == b
        record(f"V2b batched==lockstep ({tag})", ok, f"wall {wl:.1f}s lockstep, {wb:.1f}s batched")

    # Speed: 4 reticles, 20000 cycles
    sp = OPEN + ["--op", "read", "--cycles", 20000, "--inject-seed", SEED]
    speed = {}
    for tag, extra in (("lockstep", []), ("batch_10ns", ["--batch-ns", "10"]), ("batch_inf", ["--batch-ns", "1000000"])):
        _, w, _ = run_r4_case(exe, "speed_" + tag, cfg_d2d4, 4, sp + extra)
        speed[tag] = round(w, 2)
    one_out, w1, _ = run_r4_case(exe, "speed_single", cfg_d2d4, 1, sp)
    speed["single"] = round(w1, 2)
    record("Speed 4 reticles 20000 cycles", True, json.dumps(speed))

    ok = all(r["pass"] for r in rows)
    VER.mkdir(parents=True, exist_ok=True)
    (VER / "wp1.json").write_text(json.dumps({"pass": ok, "laps": laps, "d2d_on_vs_off": diff, "speed_s": speed,
                                              "rows": rows}, indent=2) + "\n")
    print("\nOVERALL", "PASS" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
