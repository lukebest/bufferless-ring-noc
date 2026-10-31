#!/usr/bin/env python3
"""Resumable parallel sweep over the 2x2 reticle harness (experiment sets E0..E5, see plan WP5).

Per run: artifacts/reticle4_sim/runs/<name>/ with args.json (knobs + command line), sched.csv (collective sets),
summary.json / exec.json / rg.json (written by the simulator), stdout.log and status.json (status ok|fail|timeout,
exit code, wall time, peak RSS).  A run with a status.json is skipped on the next invocation (--retry-timeouts /
--retry-failed / --force override).  After the pool finishes, artifacts/reticle4_sim/sweep.json is merged from every run
dir found (one flat row per run: set, knobs k_*, summary s_*, exec x_*, rg rg_*).

Usage: sweep_r4.py [--set E1,E2,...] [--workers 12] [--timeout 1800] [--dry-run] [--merge-only] [--limit N]
  --limit N   run only the first N not-yet-completed runs of every selected set (smoke test)

Conventions (documented choices):
  E1 uses the plain open-loop generator (inject and retry = base scheme) with --batch-ns -1 (horizon batching, bit-exact
  with lockstep, see verify_wp2).  Collective runs (E2, E3, E5) and every request-grant run (E4, E5 background) are
  lockstep (--batch-ns 0), required by the executor and by rg.
  E2 rooted ops use root 0 (corner of R0) and, for reduce/broadcast at 1 and 16 KB, root 47 = R0 core (5,7) (adjacent to the
  H and V D2D edges) with algos hier_tree, 2d_rs_ag, rd_2d (a priori choice, not the measured best).
  Mixed runs (E5): collective flits bypass request-grant; background goes through --rg-scheme.
"""
import argparse
import csv
import json
import os
import shutil
import signal
import subprocess
import sys
import time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
sys.path.insert(0, str(HERE))
import run_r4  # noqa: E402
import sched_gen as sg  # noqa: E402

ART = REPO / "artifacts/reticle4_sim"
RUNS = ART / "runs"
CFG = ART / "sweep_cfg"
SWEEP = ART / "sweep.json"
SETS = ("E0", "E1", "E2", "E3", "E4", "E5")
# Rough wall-seconds per run for --dry-run (updated from the smoke test, see report).
EST_S = {"E0": 10, "E1": 65, "E2": 40, "E3": 40, "E4": 100, "E5": 30}
CENTRAL = 47  # R0 local (row 5, col 7)
EP_LIMITED = ["--ep-rx-fifo", "10", "--ep-drain", "1"]


def fmt(v):
    return ("%g" % v).replace(".", "p") if isinstance(v, float) else str(v)


def chunk_for(op, size):  # same as verify_wp3
    return 0 if op in ("gather", "allgather") else min(size, max(1024, size // 8))


def run(set_, name, args, knobs, sched=None, **kw):
    return {"set": set_, "name": name, "sim_args": [str(a) for a in args], "knobs": knobs, "sched": sched, **kw}


# ------------------------------------------------------------------ experiment sets
def set_e0():
    out = []
    srcs = [(0, 0), (0, 3), (0, 7), (3, 0), (3, 5), (5, 7)]
    script, t = [], 10
    for (r, c) in srcs:
        script.append(f"3:{8 * r + c}:{48 + 8 * r + 7}:{t}")  # R0 -> R1 same row, far column (as verify_wp2 V3)
        t += 100
    for clk in ("1,1,1,1", "1,0.8,1,1"):
        out.append(run("E0", "E0_zero_load_clk_" + clk.replace(",", "_").replace(".", "p"),
                       ["--mode", "global", "--traffic", "script", "--script", ",".join(script), "--events", "--cycles", 2000, "--clk-ratio", clk],
                       {"clk_ratio": clk, "traffic": "script"}, e0=True))
    return out


def open_args(traffic, p, msg, cycles=8000, warm=2000):
    return ["--inject-prob", p, "--msg-flits", msg, "--cycles", cycles, "--warmup", warm] + traffic


def set_e1():
    cross = ["--traffic", "cross", "--cross-frac", 0.8]
    variants = [("default", {}, [])]
    for v in ("4", "2", "1"):
        variants.append((f"ports{v}", {"d2d_ports": v}, ["--d2d-ports", v]))
    for v in (10, 40):
        variants.append((f"lat{v}", {"d2d_lat": v}, ["--d2d-lat", v]))
    for v in ("1,0.9,0.9,1", "1,0.8,0.8,1"):
        variants.append(("clk" + v.replace(",", "_").replace(".", "p"), {"clk_ratio": v}, ["--clk-ratio", v]))
    for v in (16, 32, 128):
        variants.append((f"afifo{v}", {"afifo_depth": v, "d2d_txbuf": v}, ["--afifo-depth", v, "--d2d-txbuf", v]))
    for v in ("yx", "xy_yx"):
        variants.append(("route_" + v, {"route": v}, ["--route", v]))
    out = []
    for tag, kn, va in variants:
        for p in (0.05, 0.1, 0.2):
            out.append(run("E1", f"E1_{tag}_p{fmt(p)}", ["--mode", "global"] + open_args(cross, p, 8) + va + ["--batch-ns", -1],
                           dict({"traffic": "cross", "cross_frac": 0.8, "p": p, "msg": 8, "scheme": "none", "variant": tag}, **kn)))
    return out


def coll(set_, name, op, algo, size, pace, root=0, extra=(), knobs=None, kmax=None):
    kmax = (4 if algo == "one_shot_row" else 0) if kmax is None else kmax
    sched = {"op": op, "algo": algo, "size": size, "root": root, "pace": pace, "chunk": chunk_for(op, size), "kmax": kmax}
    kn = {"op": op, "algo": algo, "size_B": size, "root": root, "pace": "on" if pace else "off", "pace_kmax": kmax}
    kn.update(knobs or {})
    return run(set_, name, ["--mode", "global", "--traffic", "sched", "--sched", "@SCHED@"] + list(extra), kn, sched=sched)


def set_e2():
    out = []
    for op in ("allreduce", "reduce", "broadcast"):
        for kb in (1, 4, 16, 64, 256):
            for algo in sg.ALGOS:
                for pace in (True, False):
                    out.append(coll("E2", f"E2_{op}_{kb}K_{algo}_{'pon' if pace else 'poff'}", op, algo, kb * 1024, pace))
    for op in ("allgather", "gather"):
        for b in (64, 256):
            for algo in ("hier_tree", "2d_rs_ag", "rd_2d", "one_shot_row"):
                for pace in (True, False):
                    out.append(coll("E2", f"E2_{op}_{b}B_{algo}_{'pon' if pace else 'poff'}", op, algo, b, pace))
    for op in ("reduce", "broadcast"):
        for kb in (1, 16):
            for algo in ("hier_tree", "2d_rs_ag", "rd_2d"):
                for pace in (True, False):
                    out.append(coll("E2", f"E2_{op}_{kb}K_{algo}_{'pon' if pace else 'poff'}_root{CENTRAL}", op, algo, kb * 1024, pace, root=CENTRAL))
    return out


def set_e3():
    out, seen = [], set()
    cfgs = []
    for lat in (10, 20, 40):
        for clk in ("1,1,1,1", "1,0.8,0.8,1"):
            cfgs.append((lat, clk, "full"))
    cfgs.append((20, "1,1,1,1", "2"))
    for algo in ("hier_tree", "2d_rs_ag", "rd_2d"):
        for kb in (1, 16, 256):
            for lat, clk, ports in cfgs:
                tag = f"lat{lat}_clk{clk.replace(',', '_').replace('.', 'p')}_ports{ports}"
                name = f"E3_allreduce_{kb}K_{algo}_{tag}"
                if name in seen:
                    continue
                seen.add(name)
                out.append(coll("E3", name, "allreduce", algo, kb * 1024, False,
                                extra=["--d2d-lat", lat, "--clk-ratio", clk, "--d2d-ports", ports],
                                knobs={"d2d_lat": lat, "clk_ratio": clk, "d2d_ports": ports}))
    return out


TRAFFIC = {
    "uniform": ["--traffic", "uniform", "--global"],
    "hot24": ["--traffic", "hotspot", "--global", "--hotspot-sources", 24],  # as verify_wp4c: other cores uniform at same p
    "cross0.8": ["--traffic", "cross", "--cross-frac", 0.8],
}


def set_e4():
    out = []
    for sch in ("base", "cma_local", "rg_dst", "rg_hier", "rg_spec", "rg_adapt"):
        for tn, ta in TRAFFIC.items():
            for ep in ("unlimited", "fifo10_drain1"):
                for msg in ((8, 32) if tn == "hot24" else (8,)):
                    for p in (0.02, 0.05, 0.1, 0.15, 0.2, 0.3):
                        args = ["--mode", "global", "--rg-scheme", sch] + open_args(ta, p, msg) + ["--watchdog", 8000]
                        if ep != "unlimited":
                            args += EP_LIMITED
                        out.append(run("E4", f"E4_{sch}_{tn}_m{msg}_{ep}_p{fmt(p)}", args,
                                       {"scheme": sch, "traffic": tn, "p": p, "msg": msg, "endpoint": ep}))
    return out


def set_e5():
    out = []
    for algo, size in (("rd_2d", 4096), ("2d_rs_ag", 65536)):
        for ep in ("unlimited", "fifo10_drain1"):
            epa = [] if ep == "unlimited" else EP_LIMITED
            tag = f"E5_allreduce_{size // 1024}K_{algo}_{ep}"
            out.append(coll("E5", tag + "_nobg", "allreduce", algo, size, True, extra=epa,
                            knobs={"bg_traffic": "none", "bg_prob": 0, "bg_scheme": "none", "endpoint": ep}))
            for bg in ("uniform", "hot24"):
                for bp in (0.05, 0.1):
                    for sch in ("base", "cma_local", "rg_adapt"):
                        out.append(coll("E5", f"{tag}_{bg}_bp{fmt(bp)}_{sch}", "allreduce", algo, size, True,
                                        extra=["--bg-traffic", bg, "--bg-prob", bp, "--bg-msg-flits", 8, "--rg-scheme", sch,
                                               "--watchdog", 8000] + epa,
                                        knobs={"bg_traffic": bg, "bg_prob": bp, "bg_scheme": sch, "endpoint": ep}))
    return out


BUILDERS = {"E0": set_e0, "E1": set_e1, "E2": set_e2, "E3": set_e3, "E4": set_e4, "E5": set_e5}


# ------------------------------------------------------------------ execution
def flatten(d, prefix, out, skip=("links", "phases", "problems", "why")):
    for k, v in d.items():
        if k in skip:
            continue
        if isinstance(v, dict):
            flatten(v, prefix + k + "_", out, skip)
        elif isinstance(v, list):
            if all(isinstance(x, (int, float)) for x in v) and len(v) <= 5:
                out[prefix + k] = ",".join(str(x) for x in v)
        else:
            out[prefix + k] = v


def e0_extract(rd):
    rows = list(csv.DictReader(open(rd / "events.csv")))
    seg = [float(r["t_pop0"]) - float(r["t_enter0"]) for r in rows]
    pre = [float(r["t_enter0"]) - float(r["t_inj"]) for r in rows]
    tot = [float(r["t_final"]) - float(r["t_inj"]) for r in rows]
    return {"d2d_seg_ns_min": min(seg), "d2d_seg_ns_max": max(seg), "to_d2d_ns_avg": sum(pre) / len(pre), "total_ns_avg": sum(tot) / len(tot), "flits": len(rows)}


def execute(job):
    spec, exe, timeout, force = job
    rd = RUNS / spec["name"]
    st_file = rd / "status.json"
    if st_file.exists() and not force:
        return spec["name"], "skipped"
    if rd.exists():
        shutil.rmtree(rd)
    rd.mkdir(parents=True)
    args = list(spec["sim_args"])
    t0 = time.time()
    if spec["sched"]:
        sc = spec["sched"]
        s = sg.generate_sched(sc["op"], sc["algo"], sc["size"], sc["root"], sc["chunk"], sc["pace"], sc["kmax"])
        bad = sg.check(s)
        if bad:
            (rd / "args.json").write_text(json.dumps(spec, indent=1))
            st_file.write_text(json.dumps({"status": "fail", "exit": -1, "why": "schedule check: " + str(bad)}))
            return spec["name"], "fail"
        (rd / "sched.csv").write_text(sg.to_csv(s))
        args = [str(rd / "sched.csv") if a == "@SCHED@" else a for a in args]
    cmd = [str(exe), "--config", str(CFG), "--output", str(rd)] + args
    (rd / "args.json").write_text(json.dumps({**spec, "cmd": " ".join(cmd)}, indent=1))
    t1 = time.time()
    with (rd / "stdout.log").open("w") as fh:
        proc = subprocess.Popen(cmd, cwd=str(rd), stdout=fh, stderr=subprocess.STDOUT, start_new_session=True)
        status, code, rss = "ok", None, 0.0
        while True:
            pid, ws, ru = os.wait4(proc.pid, os.WNOHANG)
            if pid:
                code = os.waitstatus_to_exitcode(ws)
                rss = ru.ru_maxrss / 1024.0
                break
            if time.time() - t1 > timeout:
                os.killpg(proc.pid, signal.SIGKILL)
                _, ws, ru = os.wait4(proc.pid, 0)
                code, rss, status = -9, ru.ru_maxrss / 1024.0, "timeout"
                break
            time.sleep(0.25)
    proc.returncode = code
    if status == "ok" and code == 8:
        status = "starved"  # collective unfinished under background traffic; see R4Global::run
    elif status == "ok" and code != 0:
        status = "fail"
    for junk in list(rd.glob("*_Perf.csv")) + list(rd.glob("*_Debug.txt")):  # library side files in cwd
        junk.unlink()
    st = {"status": status, "exit": code, "wall_s": round(time.time() - t1, 2), "gen_s": round(t1 - t0, 2), "rss_mb": round(rss, 1)}
    if spec.get("e0") and status == "ok":
        st["e0"] = e0_extract(rd)
    st_file.write_text(json.dumps(st, indent=1))
    return spec["name"], status


def merge():
    rows = []
    for rd in sorted(RUNS.iterdir()):
        if not (rd / "status.json").exists() or not (rd / "args.json").exists():
            continue
        spec = json.loads((rd / "args.json").read_text())
        if spec.get("set") not in SETS:
            continue
        st = json.loads((rd / "status.json").read_text())
        row = {"name": spec["name"], "set": spec["set"], "status": st["status"], "exit": st["exit"], "wall_s": st.get("wall_s"), "rss_mb": st.get("rss_mb")}
        for k, v in spec["knobs"].items():
            row["k_" + k] = v
        for fn, pre in (("summary.json", "s_"), ("exec.json", "x_"), ("rg.json", "rg_")):
            try:
                flatten(json.loads((rd / fn).read_text()), pre, row)
            except Exception:
                pass
        if "e0" in st:
            for k, v in st["e0"].items():
                row["e0_" + k] = v
        rows.append(row)
    SWEEP.write_text(json.dumps({"runs": len(rows), "rows": rows}, indent=0))
    return rows


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--set", default=",".join(SETS))
    ap.add_argument("--workers", type=int, default=12)
    ap.add_argument("--timeout", type=int, default=1800)
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--merge-only", action="store_true")
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--retry-timeouts", action="store_true")
    ap.add_argument("--retry-failed", action="store_true")
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--skip-hash", action="store_true")
    a = ap.parse_args()
    sets = [s.strip().upper() for s in a.set.split(",") if s.strip()]
    for s in sets:
        if s not in BUILDERS:
            ap.error("unknown set " + s)
    plan = {s: BUILDERS[s]() for s in sets}
    names = [r["name"] for rs in plan.values() for r in rs]
    assert len(names) == len(set(names)), "duplicate run names"
    RUNS.mkdir(parents=True, exist_ok=True)

    def pending(spec):
        f = RUNS / spec["name"] / "status.json"
        if not f.exists() or a.force:
            return True
        s = json.loads(f.read_text()).get("status")
        return (s == "timeout" and a.retry_timeouts) or (s == "fail" and a.retry_failed)

    if a.dry_run:
        tot = 0.0
        for s, rs in plan.items():
            n_pend = sum(1 for r in rs if pending(r))
            est = n_pend * EST_S[s] / a.workers
            tot += est
            print(f"{s}: {len(rs)} runs ({n_pend} pending), guess {EST_S[s]} s/run -> {est / 60:.0f} min at {a.workers} workers")
        print(f"total {sum(len(r) for r in plan.values())} runs, estimated {tot / 3600:.1f} h")
        return 0
    if not a.merge_only:
        exe = run_r4.build(16, not a.skip_hash)
        if not (CFG / "gen_r4.json").exists():
            run_r4.generate(CFG, 4, 0, True, 1)
        todo = []
        for s, rs in plan.items():
            p = [r for r in rs if pending(r)]
            todo += p[:a.limit] if a.limit else p
        # longest sets first for load balance
        order = {"E4": 0, "E5": 1, "E2": 2, "E3": 3, "E1": 4, "E0": 5}
        todo.sort(key=lambda r: order[r["set"]])
        # a retried run is rerun from scratch
        jobs = [(r, str(exe), a.timeout, True) for r in todo]
        print(f"running {len(jobs)} runs with {a.workers} workers (exe {exe})", flush=True)
        t0 = time.time()
        counts = {}
        with ProcessPoolExecutor(max_workers=a.workers) as pool:
            for i, (name, status) in enumerate(pool.map(execute, jobs, chunksize=1), 1):
                counts[status] = counts.get(status, 0) + 1
                print(f"[{i}/{len(jobs)}] {status:8s} {name}  ({time.time() - t0:.0f}s)", flush=True)
        print("done", counts)
    rows = merge()
    print(f"merged {len(rows)} runs -> {SWEEP}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
