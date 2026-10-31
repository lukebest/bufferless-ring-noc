#!/usr/bin/env python3
"""WP4c: request-grant vs base with a limited-capacity endpoint (--ep-rx-fifo / --ep-drain).

Saves artifacts/reticle4_sim/verify/wp4c.json. hot24: 24 sources send everything to core 0, the other cores
send uniform global traffic at the same p (victim traffic).
"""
import json
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
sys.path.insert(0, str(HERE))
import run_r4  # noqa: E402

VER = REPO / "artifacts/reticle4_sim/verify"
WORK = VER / "wp4c_runs"
JOBS = 8


def go(exe, cfg, name, args):
    out = WORK / name
    code, wall, _ = run_r4.run_sim(exe, cfg, out, ["--mode", "global"] + [str(a) for a in args])
    res = {"name": name, "code": code, "wall": wall}
    try:
        res["rg"] = json.loads((out / "rg.json").read_text())
        res["sum"] = json.loads((out / "summary.json").read_text())
    except Exception:
        pass
    return res


def main():
    VER.mkdir(parents=True, exist_ok=True)
    exe = run_r4.build(16)
    cfg = WORK / "cfg"
    run_r4.generate(cfg, 4, 0, True, 1)
    traffic = {
        "uniform": ["--traffic", "uniform", "--global"],
        "hot24": ["--traffic", "hotspot", "--global", "--hotspot-sources", 24],
        "cross0.8": ["--traffic", "cross", "--cross-frac", 0.8],
    }
    schemes = ("base", "cma_local", "rg_dst", "rg_hier", "rg_adapt")
    jobs = []
    for drain in (1, 2):
        for sch in schemes:
            for tn, ta in traffic.items():
                for p in (0.05, 0.2):
                    for mf in (8, 32):
                        jobs.append((f"c_{sch}_{tn}_p{p}_m{mf}_d{drain}", {"scheme": sch, "traffic": tn, "p": p, "msg": mf, "drain": drain},
                                     ["--rg-scheme", sch, "--inject-prob", p, "--msg-flits", mf, "--cycles", 8000, "--warmup", 2000,
                                      "--ep-rx-fifo", 10, "--ep-drain", drain, "--watchdog", 8000] + ta))
    with ThreadPoolExecutor(max_workers=JOBS) as pool:
        runs = list(pool.map(lambda j: go(exe, cfg, j[0], j[2]), jobs))
    table = []
    for (name, meta, _), r in zip(jobs, runs):
        g = r.get("rg")
        row = dict(meta, code=r["code"])
        if g:
            row.update(thr=g["throughput_flits_per_core_cycle"], offered=g["offered_flits_per_core_cycle"], avg_ns=g["avg_msg_lat_ns"],
                       p99_ns=g["p99_msg_lat_ns"], jain=g["jain"], hot_rx=g["hotspot_rx_flits_per_cycle"], victim_thr=g["victim_thr"],
                       hotsrc_thr=g["hotsrc_thr"], eject_fail_per_cycle=g["eject_fail_per_cycle"], eject_fail=g["eject_fail"],
                       ctrl=g["ctrl_overhead"], dropped=g["dropped_msgs"], ep_fifo_max=g["ep_fifo_max"], deadlock=r["sum"].get("deadlock"))
        table.append(row)
    (VER / "wp4c.json").write_text(json.dumps({"ep_rx_fifo": 10, "cycles": 8000, "warmup": 2000, "runs": table}, indent=1))
    print(f"{'dr':>2s} {'scheme':10s} {'traffic':9s} {'p':5s} {'m':>3s} {'thr':>7s} {'avg':>7s} {'p99':>7s} {'jain':>6s} {'hotrx':>6s} {'vict':>7s} {'ejf/c':>7s}")
    for t in table:
        if "thr" not in t:
            print(t)
            continue
        print(f"{t['drain']:2d} {t['scheme']:10s} {t['traffic']:9s} {t['p']:5} {t['msg']:3d} {t['thr']:7.4f} {t['avg_ns']:7.1f} {t['p99_ns']:7.1f} "
              f"{t['jain']:6.3f} {t['hot_rx']:6.3f} {t['victim_thr']:7.4f} {t['eject_fail_per_cycle']:7.2f}")
    return 0 if all(t["code"] == 0 for t in table) else 1


if __name__ == "__main__":
    sys.exit(main())
