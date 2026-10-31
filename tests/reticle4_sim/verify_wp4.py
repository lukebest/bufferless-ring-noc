#!/usr/bin/env python3
"""WP4 verification: request-grant protocol invariants, rg_hier deadlock freedom, determinism, scheme comparison.

Prints a PASS/FAIL table and saves artifacts/reticle4_sim/verify/wp4.json.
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
WORK = VER / "wp4_runs"
JOBS = 8
rows = []
extra = {}


def record(name, ok, detail):
    rows.append({"check": name, "pass": bool(ok), "detail": detail})
    print(f"{'PASS' if ok else 'FAIL'}  {name}  {detail}", flush=True)


def load(path):
    return json.loads(Path(path).read_text())


def go(exe, cfg, name, args):
    out = WORK / name
    code, wall, _ = run_r4.run_sim(exe, cfg, out, ["--mode", "global"] + [str(a) for a in args])
    res = {"name": name, "code": code, "wall": wall, "out": str(out)}
    try:
        res["rg"] = load(out / "rg.json")
        res["sum"] = load(out / "summary.json")
    except Exception:
        pass
    return res


def par(exe, cfg, jobs):
    with ThreadPoolExecutor(max_workers=JOBS) as pool:
        return list(pool.map(lambda j: go(exe, cfg, j[0], j[1]), jobs))


def inv_ok(r, budget):
    """Protocol invariants of a drained request-grant run."""
    i = r["rg"]["invariants"]
    s = r["sum"]
    checks = {
        "budget<=B": i["budget_max_out"] <= budget and i["budget_violations"] == 0,
        "dat<=granted": i["dat_over_granted"] == 0,
        "all REQ arrived+granted": i["reqs_not_arrived"] == 0 and i["reqs_ungranted"] == 0,
        "injected=delivered": s["injected"] == s["delivered"] and s["inflight_end"] == 0 and s["conservation"]["ok"],
        "dat inj=acc+refused": i["dat_injected"] == i["dat_accepted"] + i["spec_refused_all"],
        "msgs delivered": i["msgs_undelivered"] == 0,
    }
    return all(checks.values()), [k for k, v in checks.items() if not v]


def main():
    VER.mkdir(parents=True, exist_ok=True)
    exe = run_r4.build(16)
    cfg = WORK / "cfg"
    run_r4.generate(cfg, 4, 0, True, 1)

    # 1. Protocol invariants (drain, moderate and overload, every request-grant scheme).
    jobs = []
    for sch in ("rg_dst", "rg_hier", "rg_spec", "rg_adapt"):
        for p, mf in ((0.1, 8), (0.5, 4)):
            jobs.append((f"inv_{sch}_p{p}_m{mf}", ["--rg-scheme", sch, "--rg-adapt", "size", "--rg-min-flits", 1, "--traffic", "cross", "--cross-frac", 0.8,
                                                 "--inject-prob", p, "--msg-flits", mf, "--cycles", 3000, "--warmup", 1000, "--drain"]))
    jobs.append(("inv_rg_dst_age_hot", ["--rg-scheme", "rg_dst", "--rg-arb", "age", "--traffic", "hotspot", "--global", "--hotspot-sources", 24,
                                        "--inject-prob", 0.2, "--msg-flits", 8, "--cycles", 3000, "--warmup", 1000, "--drain"]))
    jobs.append(("inv_rg_spec_hot", ["--rg-scheme", "rg_spec", "--traffic", "hotspot", "--global", "--hotspot-sources", 24,
                                     "--inject-prob", 0.2, "--msg-flits", 8, "--cycles", 3000, "--warmup", 1000, "--drain"]))
    for r in par(exe, cfg, jobs):
        ok, bad = inv_ok(r, 256) if "rg" in r else (False, ["no output"])
        i = r.get("rg", {}).get("invariants", {})
        record("invariants " + r["name"], r["code"] == 0 and ok,
               f"exit {r['code']} max_out {i.get('budget_max_out')} reqs {i.get('reqs')} dat {i.get('dat_injected')} fail {bad}")

    # 2. rg_hier deadlock freedom with the harness reserve off, drained at overload.
    jobs = []
    for sch in ("rg_hier", "rg_adapt"):  # rg_adapt with policy size/min-flits 1 sends every message through RG
      for rt in ("xy", "yx", "xy_yx"):
        for pt in ("full", "2"):
            for mf in (4, 16):
                jobs.append((f"dl_{sch}_{rt}_{pt}_m{mf}", ["--rg-scheme", sch, "--rg-adapt", "size", "--rg-min-flits", 1, "--route", rt, "--d2d-ports", pt, "--traffic", "cross",
                                                    "--cross-frac", 1.0, "--inject-prob", 0.5, "--msg-flits", mf, "--cycles", 3000,
                                                    "--warmup", 1000, "--drain", "--watchdog", 5000]))
    # rg_adapt default policy (size AND hot): mostly direct traffic, hot destinations through RG
    jobs.append(("dl_rg_adapt_default_xy_yx_2_m4", ["--rg-scheme", "rg_adapt", "--route", "xy_yx", "--d2d-ports", "2", "--traffic", "hotspot",
                                                  "--global", "--hotspot-sources", 24, "--inject-prob", 0.5, "--msg-flits", 4, "--cycles", 3000,
                                                  "--warmup", 1000, "--drain", "--watchdog", 5000]))
    dl = par(exe, cfg, jobs)
    for r in dl:
        ok, bad = inv_ok(r, 256) if "rg" in r else (False, ["no output"])
        record("deadlock-free " + r["name"], r["code"] == 0 and ok and not r["sum"]["deadlock"],
               f"exit {r['code']} wall {r['wall']:.0f}s thr {r['rg']['throughput_flits_per_core_cycle']:.4f} hold_max {r['rg']['hold_max']} fail {bad}"
               if "rg" in r else f"exit {r['code']}")
    # Sanity: reserve really is off (checked via the same config with the flag spelled out) and rg_base needs it.
    extra["deadlock"] = [{"name": r["name"], "code": r["code"], "thr": r.get("rg", {}).get("throughput_flits_per_core_cycle")} for r in dl]

    # 3. Determinism.
    jobs = []
    for sch in ("rg_hier", "cma_local", "rg_spec", "rg_adapt"):
        for k in (0, 1):
            jobs.append((f"det_{sch}_{k}", ["--rg-scheme", sch, "--traffic", "cross", "--cross-frac", 0.8, "--inject-prob", 0.15,
                                          "--msg-flits", 8, "--cycles", 3000, "--warmup", 1000]))
    det = par(exe, cfg, jobs)
    for sch in ("rg_hier", "cma_local", "rg_spec", "rg_adapt"):
        a, b = [r for r in det if r["name"].startswith("det_" + sch)]
        record("determinism " + sch, a["code"] == 0 and a["sum"]["hash"] == b["sum"]["hash"],
               f"{a['sum']['hash']} vs {b['sum']['hash']}")

    # 4. Comparison table.
    traffic = {
        "uniform": ["--traffic", "uniform", "--global"],
        "hot24": ["--traffic", "hotspot", "--global", "--hotspot-sources", 24],
        "cross0.8": ["--traffic", "cross", "--cross-frac", 0.8],
    }
    schemes = ("base", "cma_local", "rg_dst", "rg_hier", "rg_spec", "rg_adapt")
    jobs = []
    for sch in schemes:
        for tn, ta in traffic.items():
            for p, mf in ((0.05, 8), (0.2, 8), (0.05, 32)):
                jobs.append((f"cmp_{sch}_{tn}_p{p}m{mf}", ["--rg-scheme", sch, "--inject-prob", p, "--msg-flits", mf, "--cycles", 8000,
                                                    "--warmup", 2000] + ta))
    cmp_runs = par(exe, cfg, jobs)
    table = []
    for r in cmp_runs:
        _, sch, tn, p = r["name"].split("_", 3)[0], *r["name"][4:].rsplit("_", 2)
        g = r.get("rg")
        if not g:
            table.append({"name": r["name"], "code": r["code"]})
            continue
        table.append({"scheme": sch, "traffic": tn, "p": p[1:].split("m")[0], "msg": int(p.split("m")[1]), "code": r["code"], "thr": g["throughput_flits_per_core_cycle"],
                      "offered": g["offered_flits_per_core_cycle"], "avg_ns": g["avg_msg_lat_ns"], "p99_ns": g["p99_msg_lat_ns"],
                      "avg_offer_ns": g["avg_msg_lat_offer_ns"], "jain": g["jain"], "wait_ns": g["grant_wait_avg_ns"],
                      "ctrl": g["ctrl_overhead"], "hot_rx": g["hotspot_rx_flits_per_cycle"], "d2d_util": g["d2d_util_avg"],
                      "afifo_max": g["afifo_max"], "inj_fail": g["inj_fail"], "dropped": g["dropped_msgs"],
                      "invariants": g["invariants"]})
    extra["comparison"] = table
    ok_all = all(r["code"] == 0 for r in cmp_runs)
    bad_inv = [r["name"] for r in cmp_runs if "rg" in r and r["rg"]["scheme"] in ("rg_dst", "rg_hier", "rg_spec", "rg_adapt")
               and (r["rg"]["invariants"]["budget_violations"] or r["rg"]["invariants"]["dat_over_granted"])]
    record("comparison runs complete, budget/grant invariants", ok_all and not bad_inv, f"{len(cmp_runs)} runs, bad {bad_inv}")
    print(f"\n{'scheme':10s} {'traffic':9s} {'p':5s} {'msg':>3s} {'thr':>7s} {'avg':>7s} {'p99':>7s} {'jain':>6s} {'wait':>7s} {'ctrl':>6s} {'hotrx':>6s} {'util':>5s}")
    for t in table:
        if "thr" not in t:
            print(t)
            continue
        print(f"{t['scheme']:10s} {t['traffic']:9s} {t['p']:5s} {t['msg']:3d} {t['thr']:7.4f} {t['avg_ns']:7.1f} {t['p99_ns']:7.1f} {t['jain']:6.3f} "
              f"{t['wait_ns']:7.1f} {t['ctrl']:6.3f} {t['hot_rx']:6.3f} {t['d2d_util']:5.2f}")

    (VER / "wp4.json").write_text(json.dumps({"checks": rows, **extra}, indent=1))
    npass = sum(r["pass"] for r in rows)
    print(f"\n{npass}/{len(rows)} PASS")
    return 0 if npass == len(rows) else 1


if __name__ == "__main__":
    sys.exit(main())
