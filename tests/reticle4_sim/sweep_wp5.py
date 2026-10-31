#!/usr/bin/env python3
"""WP5 sweeps: closed-workload makespan over the request-grant schemes.

--phase p1 (the default) is the original matrix. --phase final adds the core-order and rg_lrf points,
plus the open-window controls, and writes under wp5/final. Every run dir gets args.json, status.json, rg.json.

Usage: sweep_wp5.py [--phase p1|final] [--workers 14] [--timeout 1800] [--dry-run] [--merge-only] [--force] [--smoke]
"""
import argparse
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
import sweep_r4 as sw  # noqa: E402

ART = REPO / "artifacts/reticle4_sim/wp5"
RUNS = ART / "runs"
CFG = sw.CFG
SCHEMES = ("base", "rg_dst", "rg_hier", "rg_spec", "rg_adapt", "cma_local")
# --phase final. The P1 schemes keep the flags they had there; rg_lda uses its defaults and is expected to fail.
FINAL_POINTS = [
    ("base", ["--rg-scheme", "base"]),
    ("base_random", ["--rg-scheme", "base", "--core-order", "random"]),
    ("rg_dst", ["--rg-scheme", "rg_dst"]),
    ("rg_spec", ["--rg-scheme", "rg_spec"]),
    ("cma_local", ["--rg-scheme", "cma_local"]),
    ("rg_lda", ["--rg-scheme", "rg_lda"]),
    ("lrf_b0_port_lat4", ["--rg-scheme", "rg_lrf", "--rg-lrf-bits", 0, "--rg-lrf-scope", "port", "--rg-lrf-lat", 4]),
    ("lrf_b1_port_lat4", ["--rg-scheme", "rg_lrf", "--rg-lrf-bits", 1, "--rg-lrf-scope", "port", "--rg-lrf-lat", 4]),
    ("lrf_b3_port_lat4", ["--rg-scheme", "rg_lrf", "--rg-lrf-bits", 3, "--rg-lrf-scope", "port", "--rg-lrf-lat", 4]),
    ("lrf_b3_reticle_lat4", ["--rg-scheme", "rg_lrf", "--rg-lrf-bits", 3, "--rg-lrf-scope", "reticle", "--rg-lrf-lat", 4]),
    ("lrf_b3_port_lat8", ["--rg-scheme", "rg_lrf", "--rg-lrf-bits", 3, "--rg-lrf-scope", "port", "--rg-lrf-lat", 8]),
    ("lrf_b3_reticle_lat8", ["--rg-scheme", "rg_lrf", "--rg-lrf-bits", 3, "--rg-lrf-scope", "reticle", "--rg-lrf-lat", 8]),
    # No-RG controls: the same base injection with the open window lifted, so a gain from dropping the window is visible.
    ("base_open4096", ["--rg-scheme", "base", "--rg-open", 4096]),
    ("base_random_open4096", ["--rg-scheme", "base", "--rg-open", 4096, "--core-order", "random"]),
]
DSTS = {
    "uniform": ["--wl-dst", "uniform"],
    "cross": ["--wl-dst", "cross", "--cross-frac", "0.8"],
    "hot": ["--wl-dst", "hot"],
    "zipf": ["--wl-dst", "zipf"],
}
ARR = {
    "batch": ["--wl-arrival", "batch"],
    "poisson": ["--wl-arrival", "poisson", "--wl-rate", "0.15"],
}
FINAL_ARR = {
    "batch": ["--wl-arrival", "batch"],
    "poisson": ["--wl-arrival", "poisson", "--wl-rate", "0.3"],
}
EP = {"unlimited": [], "fifo10_drain1": sw.EP_LIMITED}


def final_cells(msgs):
    """16 workload cells x the final points. rg_lda is included and expected to fail."""
    out = []
    for tag, flags in FINAL_POINTS:
        for dn, da in DSTS.items():
            for en, ea in EP.items():
                for an, aa in FINAL_ARR.items():
                    name = f"F_{tag}_{dn}_{en}_{an}"
                    args = ["--mode", "global", "--traffic", "workload", "--wl-msgs", msgs, "--inject-seed", 1,
                            "--batch-ns", 0, "--warmup", 0, "--cycles", 20000000, "--watchdog", 80000] + flags + da + ea + aa
                    out.append({"name": name, "sim_args": [str(a) for a in args],
                                "knobs": {"scheme": tag, "dst": dn, "endpoint": en, "arrival": an, "msgs": msgs}})
    return out


def cells(msgs):
    out = []
    for sch in SCHEMES:
        for dn, da in DSTS.items():
            for en, ea in EP.items():
                for an, aa in ARR.items():
                    name = f"P1_{sch}_{dn}_{en}_{an}"
                    # rg_hier and rg_adapt deadlock in batch: their flits stop moving with every ring and
                    # link empty (known, not fixed here). Their poisson cells are kept.
                    if sch in ("rg_hier", "rg_adapt") and an == "batch":
                        continue
                    args = ["--mode", "global", "--rg-scheme", sch, "--traffic", "workload", "--wl-msgs", msgs,
                            "--inject-seed", 1, "--batch-ns", 0, "--warmup", 0, "--cycles", 20000000, "--watchdog", 80000] + da + ea + aa
                    out.append({"name": name, "sim_args": [str(a) for a in args],
                                "knobs": {"scheme": sch, "dst": dn, "endpoint": en, "arrival": an, "msgs": msgs}})
    return out


def execute(job):
    spec, exe, timeout, force, runs = job
    rd = runs / spec["name"]
    st_file = rd / "status.json"
    if st_file.exists() and not force:
        return spec["name"], json.loads(st_file.read_text()).get("status", "skipped")
    if rd.exists():
        shutil.rmtree(rd)
    rd.mkdir(parents=True)
    cmd = [str(exe), "--config", str(CFG), "--output", str(rd)] + spec["sim_args"]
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
            time.sleep(0.5)
    if status == "ok" and code != 0:
        status = "fail"
    for junk in list(rd.glob("*_Perf.csv")) + list(rd.glob("*_Debug.txt")):
        junk.unlink()
    st_file.write_text(json.dumps({"status": status, "exit": code, "wall_s": round(time.time() - t1, 2), "rss_mb": round(rss, 1)}, indent=1))
    return spec["name"], status


def row_of(rd):
    spec = json.loads((rd / "args.json").read_text())
    st = json.loads((rd / "status.json").read_text())
    row = {**spec["knobs"], "name": spec["name"], "status": st["status"], "exit": st["exit"], "wall_s": st.get("wall_s")}
    try:
        w = json.loads((rd / "rg.json").read_text())["workload"]
        for k in ("makespan_ns", "lb_ns", "lb_ratio", "lb_bind", "msgs_total", "flits_total", "msgs_undelivered",
                  "lat_mean_ns", "lat_p50_ns", "lat_p99_ns", "eject_fail", "lb_src_ns", "lb_dst_ns", "lb_link_ns", "lb_arrival_ns"):
            row[k] = w[k]
    except Exception:
        pass
    return row


def table(rows, schemes=SCHEMES):
    hdr = f"{'scheme':<22} {'dst':<8} {'endpoint':<14} {'arrival':<8} {'status':<8} {'makespan_ns':>12} {'lb_ns':>10} {'ratio':>7} {'bind':<8} {'wall_s':>8}"
    lines = [hdr, "-" * len(hdr)]
    order = {s: i for i, s in enumerate(schemes)}
    for r in sorted(rows, key=lambda r: (order.get(r["scheme"], 99), r["dst"], r["endpoint"], r["arrival"])):
        ms = r.get("makespan_ns")
        lines.append(f"{r['scheme']:<22} {r['dst']:<8} {r['endpoint']:<14} {r['arrival']:<8} {r['status']:<8} "
                     f"{ms if ms is None else round(ms, 1):>12} {round(r.get('lb_ns', 0), 1):>10} {round(r.get('lb_ratio', 0), 3):>7} "
                     f"{str(r.get('lb_bind', '-')):<8} {r.get('wall_s'):>8}")
    return "\n".join(lines)


def compact(rows, schemes):
    """One makespan per point and workload cell. A failed run shows its exit code."""
    cells_ = [(d, e, a) for d in DSTS for e in EP for a in FINAL_ARR]
    head = "point".ljust(24) + "".join(f"{d[:3]}/{e[:3]}/{a[:1]}".rjust(11) for d, e, a in cells_)
    by = {(r["scheme"], r["dst"], r["endpoint"], r["arrival"]): r for r in rows}
    lines = [head]
    for tag, _ in schemes:
        vals = []
        for d, e, a in cells_:
            r = by.get((tag, d, e, a))
            if r is None:
                vals.append("-")
            elif r.get("makespan_ns") is None:
                vals.append(f"exit {r.get('exit')}")
            else:
                vals.append(f"{r['makespan_ns']:.0f}")
        lines.append(tag.ljust(24) + "".join(v.rjust(11) for v in vals))
    return "\n".join(lines)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--phase", choices=("p1", "final"), default="p1")
    ap.add_argument("--workers", type=int, default=14)
    ap.add_argument("--timeout", type=int, default=1800)
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--merge-only", action="store_true")
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--skip-hash", action="store_true")
    ap.add_argument("--smoke", action="store_true", help="one rg_dst uniform batch run at --wl-msgs 8, then stop")
    a = ap.parse_args()
    runs = ART / "final" if a.phase == "final" else RUNS
    plan = final_cells(8 if a.smoke else 64) if a.phase == "final" else cells(8 if a.smoke else 64)
    if a.smoke and a.phase == "p1":
        plan = [c for c in plan if c["knobs"]["scheme"] == "rg_dst" and c["knobs"]["dst"] == "uniform" and c["knobs"]["arrival"] == "batch" and c["knobs"]["endpoint"] == "unlimited"]
    if a.smoke and a.phase == "final":
        plan = [c for c in plan if c["knobs"]["scheme"] == "base" and c["knobs"]["dst"] == "uniform" and c["knobs"]["arrival"] == "batch" and c["knobs"]["endpoint"] == "unlimited"]
    names = [c["name"] for c in plan]
    assert len(names) == len(set(names))
    if a.dry_run:
        print(f"{len(plan)} runs")
        return 0
    runs.mkdir(parents=True, exist_ok=True)
    if not a.merge_only:
        exe = run_r4.build(16, not a.skip_hash)
        if not (CFG / "gen_r4.json").exists():
            run_r4.generate(CFG, 4, 0, True, 1)
        todo = [c for c in plan if a.force or not (runs / c["name"] / "status.json").exists()]
        print(f"running {len(todo)} runs with {a.workers} workers", flush=True)
        t0 = time.time()
        counts = {}
        with ProcessPoolExecutor(max_workers=a.workers) as pool:
            for i, (name, status) in enumerate(pool.map(execute, [(c, str(exe), a.timeout, True, runs) for c in todo], chunksize=1), 1):
                counts[status] = counts.get(status, 0) + 1
                print(f"[{i}/{len(todo)}] {status:8s} {name}  ({time.time() - t0:.0f}s)", flush=True)
        print("done", counts)
    rows = [row_of(rd) for rd in sorted(runs.iterdir()) if (rd / "status.json").exists() and (rd / "args.json").exists()
            and json.loads((rd / "args.json").read_text()).get("knobs", {}).get("msgs") == (8 if a.smoke else 64)]
    if not a.smoke and a.phase == "p1":
        out = ART / "p1_results.json"
        out.write_text(json.dumps({"runs": len(rows), "rows": rows}, indent=1))
        text = table(rows)
        (ART / "p1_results.md").write_text(text + "\n")
        print(text)
        print(f"wrote {out}")
    elif not a.smoke:
        (runs / "table.md").write_text(compact(rows, FINAL_POINTS) + "\n")
        print(f"wrote {runs / 'table.md'}")
        print(table(rows, [t for t, _ in FINAL_POINTS]))
    else:
        print(table(rows))
    return 0


if __name__ == "__main__":
    sys.exit(main())
