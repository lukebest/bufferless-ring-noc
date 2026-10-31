#!/usr/bin/env python3
"""WP3 verification: V4 collective correctness (op x algo), V7 pacing, determinism, allreduce makespan table.

Prints a PASS/FAIL table and saves artifacts/reticle4_sim/verify/wp3.json.  Usage: verify_wp3.py [--quick]
"""
import argparse
import json
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
sys.path.insert(0, str(HERE))
import run_r4  # noqa: E402
import sched_gen as sg  # noqa: E402
run_3ddram = run_r4.run_3ddram

VER = REPO / "artifacts/reticle4_sim/verify"
WORK = VER / "wp3_runs"
JOBS = 8
ROOT = 77
rows = []
extra = {}
CYC = 0.5


def record(name, ok, detail):
    rows.append({"check": name, "pass": bool(ok), "detail": detail})
    print(f"{'PASS' if ok else 'FAIL'}  {name}  {detail}", flush=True)


def chunk_for(op, size):
    return 0 if op == "gather" or op == "allgather" else min(size, max(1024, size // 8))


def run_one(exe, cfg, name, op, algo, size, pace, root=ROOT, chunk=None, extra_args=()):
    out = WORK / name
    out.mkdir(parents=True, exist_ok=True)
    s = sg.generate_sched(op, algo, size, root, chunk_for(op, size) if chunk is None else chunk, pace)
    bad = sg.check(s)
    csv = out / "sched.csv"
    csv.write_text(sg.to_csv(s))
    code, wall, _ = run_r4.run_sim(exe, cfg, out, ["--mode", "global", "--traffic", "sched", "--sched", csv] + list(extra_args))
    res = {"name": name, "exit": code, "wall_s": round(wall, 1), "gen_check": bad, "sched": s}
    try:
        res["exec"] = json.loads((out / "exec.json").read_text())
        res["summary"] = json.loads((out / "summary.json").read_text())
    except Exception:
        pass
    return res


HOP0 = 4.0     # ns, zero-load flit latency on the rings (avg flit latency of intra-reticle traffic, measured)
XHOP0 = 4.0 + 13.5 + 4.0  # ns, one D2D hop plus ring legs


def analytic(s):
    """alpha-beta estimate: max(critical path of zero-load transfer costs, per-core injection/ejection bound, D2D port bound)."""
    fin = []
    for (src, dst, lo, hi, nbytes, op, deps, label) in s.rows:
        flits = max(1, -(-nbytes // 64))
        cross = (src // 48) != (dst // 48)
        start = max([fin[d] for d in deps], default=0.0)
        red = (-(-nbytes // 750) + 8) * CYC if op == "reduce" else 0.0
        fin.append(start + (XHOP0 if cross else HOP0) + (flits - 1) * CYC + red)
    cp = max(fin)
    inj, ej, d2d = {}, {}, {}
    for (src, dst, lo, hi, nbytes, op, deps, label) in s.rows:
        f = max(1, -(-nbytes // 64))
        inj[src] = inj.get(src, 0) + f
        ej[dst] = ej.get(dst, 0) + f
        if src // 48 != dst // 48:
            tx, rx = src // 48, dst // 48
            # D2D port: row (X crossing) or column (Y crossing); one port per direction carries 1 flit/cycle
            if (tx ^ rx) & 1:
                key = (tx, "H", (src % 48) // 8)
            else:
                key = (tx, "V", (dst % 8) if (tx ^ rx) == 2 else (dst % 8))
            d2d[key] = d2d.get(key, 0) + f
    bw = max(max(inj.values()), max(ej.values()), max(d2d.values(), default=0)) * CYC
    return {"critical_path_ns": round(cp, 1), "bandwidth_bound_ns": round(bw, 1), "estimate_ns": round(max(cp, bw) , 1),
            "steps": len(set(r[7] for r in s.rows))}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--quick", action="store_true")
    a = ap.parse_args()
    run_3ddram.verify_originals()
    exe = run_r4.build(16)
    WORK.mkdir(parents=True, exist_ok=True)
    cfg = WORK / "cfg"
    run_r4.generate(cfg, 4, 0, True, 1)
    pool = ThreadPoolExecutor(JOBS)

    # ---- V4 correctness
    # allgather/gather move 192x the per-core size (≈3000 flits/core at 1KB, minutes per run), so they use small blocks.
    def sizes_of(op):
        if op in ("allgather", "gather"):
            return [64] if a.quick else [64, 256]
        return [1024] if a.quick else [1024, 16384]
    jobs = [(op, al, sz) for op in sg.OPS for al in sg.ALGOS for sz in sizes_of(op)]
    res = list(pool.map(lambda j: run_one(exe, cfg, f"v4_{j[0]}_{j[1]}_{j[2]}", j[0], j[1], j[2], True), jobs))
    tab = {}
    for (op, al, sz), r in zip(jobs, res):
        e = r.get("exec", {})
        ok = (r["exit"] == 0 and not r["gen_check"] and e.get("ok") and e.get("executed") == e.get("transfers")
              and r["summary"]["conservation"]["ok"])
        tab[f"{op}/{al}/{sz}"] = {"exit": r["exit"], "makespan_ns": e.get("makespan_ns"), "transfers": e.get("transfers"),
                                  "problems": e.get("problems"), "gen_check": r["gen_check"], "wall_s": r["wall_s"]}
        record(f"V4 {op} {al} S={sz}", ok, json.dumps(tab[f"{op}/{al}/{sz}"]))
    extra["v4"] = tab

    # ---- negative test: the checker must catch a broken schedule (drop one transfer from a copy)
    s = sg.generate_sched("allreduce", "hier_tree", 1024, 0, 1024, True)
    s.rows.pop(5)
    for i, r in enumerate(s.rows):
        r[6] = [d - (d > 5) for d in r[6] if d != 5]
    record("V4 negative: broken schedule detected by generator check", bool(sg.check(s)), "dropped transfer 5")

    # ---- V7 pacing
    v7 = {}
    for algo in ("hier_tree", "2d_rs_ag"):
        pr = list(pool.map(lambda p: run_one(exe, cfg, f"v7_{algo}_{p}", "allreduce", algo, 4096, p == "on"), ("on", "off")))
        for p, r in zip(("on", "off"), pr):
            e = r["exec"]
            v7[f"{algo}/{p}"] = {"inject_fail": e["inject_fail_credit"] + e["inject_fail_reserve"], "startup_fail": e["inject_fail_warmup"], "flits": e["flits_sent"], "makespan_ns": e["makespan_ns"],
                                 "avg_flit_lat_ns": round(e["flit_latency_ns_avg"], 2)}
        on, off = v7[f"{algo}/on"], v7[f"{algo}/off"]
        record(f"V7 pacing {algo} allreduce 4KB", on["inject_fail"] == 0 and off["inject_fail"] >= on["inject_fail"],
               f"steady-state fails paced {on['inject_fail']} (makespan {on['makespan_ns']}, flit lat {on['avg_flit_lat_ns']}) vs unpaced {off['inject_fail']} (makespan {off['makespan_ns']}, flit lat {off['avg_flit_lat_ns']}); startup fails (ticks<=3, link credits not yet granted) {on['startup_fail']}/{off['startup_fail']}")
    extra["v7"] = v7

    # ---- determinism
    d = list(pool.map(lambda i: run_one(exe, cfg, f"det{i}", "allreduce", "2d_rs_ag", 4096, True), (0, 1)))
    same = d[0]["summary"]["hash"] == d[1]["summary"]["hash"] and d[0]["exec"]["exec_hash"] == d[1]["exec"]["exec_hash"] \
        and d[0]["exec"]["makespan_ns"] == d[1]["exec"]["makespan_ns"]
    record("V5 determinism (same schedule twice)", same, f"hash {d[0]['summary']['hash']} exec {d[0]['exec']['exec_hash']}")
    o = run_one(exe, cfg, "det_rev", "allreduce", "2d_rs_ag", 4096, True, extra_args=["--step-order", "rev"])
    record("V5 step-order independence (rev)", o["exec"]["exec_hash"] == d[0]["exec"]["exec_hash"] and o["summary"]["hash"] == d[0]["summary"]["hash"],
           f"hash {o['summary']['hash']}")

    # ---- allreduce makespan table
    ksizes = [1, 4, 16] if a.quick else [1, 4, 16, 64, 256]
    cases = [(al, k, p) for k in ksizes for al in sg.ALGOS for p in (True, False)]
    tr = list(pool.map(lambda c: run_one(exe, cfg, f"t_{c[0]}_{c[1]}k_{'p' if c[2] else 'u'}", "allreduce", c[0], c[1] * 1024, c[2], chunk=min(c[1] * 1024, max(1024, c[1] * 1024 // 8))), cases))
    table = {}
    for (al, k, p), r in zip(cases, tr):
        e = r.get("exec", {})
        ok = r["exit"] == 0 and e.get("ok")
        ent = table.setdefault(f"{al}/{k}KB", {})
        ent["paced" if p else "unpaced"] = {"makespan_ns": e.get("makespan_ns"), "inject_fail": e.get("inject_fail_total"), "ok": ok,
                                            "cp": e.get("critical_path"), "d2d_util_max": r["summary"]["d2d_util_max"] if "summary" in r else None, "wall_s": r["wall_s"]}
        if "analytic" not in ent:
            ent["analytic"] = analytic(r["sched"])
        if not ok:
            record(f"table run {al} {k}KB {'paced' if p else 'unpaced'}", False, f"exit {r['exit']} {e.get('problems')}")
    extra["allreduce_table"] = table
    print("\nallreduce makespan ns (paced/unpaced) | analytic max(cp,bw)")
    print("algo          " + "".join(f"{k:>26}KB" for k in ksizes))
    for al in sg.ALGOS:
        line = f"{al:14}"
        for k in ksizes:
            t = table[f"{al}/{k}KB"]
            line += f"  {t['paced']['makespan_ns']:>8}/{t['unpaced']['makespan_ns']:>8} | {t['analytic']['estimate_ns']:>8}"
        print(line)
    record("allreduce table complete and all runs correct", all(t[v]["ok"] for t in table.values() for v in ("paced", "unpaced")), f"{len(cases)} runs")

    ok = all(r["pass"] for r in rows)
    VER.mkdir(parents=True, exist_ok=True)
    (VER / "wp3.json").write_text(json.dumps({"pass": ok, "rows": rows, **extra}, indent=2, default=str) + "\n")
    print("\nOVERALL", "PASS" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
