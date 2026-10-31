#!/usr/bin/env python3
"""Resumable parallel v4 matrix for the 6H8V 3D-DRAM study.

Endpoint "thr" is the default (doc throughput, explicit skid). Endpoint "cap"
is the storage-exact sensitivity and lives in cfg/<scheme>_cap. A run that
already has status.json or a readable summary.json is skipped. Non-zero exits
and timeouts are recorded and do not abort the matrix.
"""
import argparse
import json
import os
import re
import subprocess
import sys
import time
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
ART = REPO / "artifacts/3ddram_soc_sim"
RUNS = ART / "runs"
SWEEP = ART / "sweep.json"

PROBS = [0.05, 0.10, 0.20, 0.35, 0.50, 0.75, 1.00]
ITAGS = (16, 64, 256)
ETAGS = (0, 10, 30)
# traffic, sources, hotspot vault. Vault 0 is the corner the CMA was tuned on.
READ_CASES = (
    ("uniform", 0, 0),
    ("hot8", 8, 0),
    ("hot24", 24, 0),
    ("hot47", 47, 0),
    ("hot24", 24, 19),
    ("hot47", 47, 46),
)
WRITE_CASES = tuple(case for case in READ_CASES if case[2] == 0)
FULL_TXNS = 48 * 512
DEFAULT_TIMEOUT = 20 * 60

VARIANTS = (
    ("credits192", ["--cma-credits", "192"]),
    ("credits768", ["--cma-credits", "768"]),
    ("aimdhi2", ["--cma-aimd-hi", "2"]),
    ("onset2", ["--cma-onset", "2"]),
    ("k4", ["--cma-k", "4"]),
    ("e8l4", ["--cma-epoch", "8", "--cma-ctrl-latency", "4"]),
    ("e32l16", ["--cma-epoch", "32", "--cma-ctrl-latency", "16"]),
)

SUMMARY_FIELDS = (
    "completed", "makespan", "victim_makespan", "hot_makespan",
    "goodput_GBps", "avg_latency", "p99_latency", "avg_latency_offer", "p99_latency_offer",
    "hot_ingress_util", "hot_egress_util", "hot_ingress", "hot_egress", "hot_cs",
    "cma_hot_epochs", "cma_onsets", "cma_grants",
    "cma_epoch", "cma_ctrl_latency", "cma_refuse", "cma_onset", "cma_credits",
    "cma_aimd_hi", "cma_aimd_lo", "cma_cinc", "cma_cmin", "cma_cmax",
    "cma_gmax", "cma_k", "cma_toff", "cma_release", "cma_flat",
    "cma_refuse_eff", "cma_aimd_hi_eff", "cma_aimd_lo_eff",
    "turn_refuse", "starve", "fifo_stall", "switch_admitted", "switch_left",
    "switch_fifo_occ", "switches_counted", "vault_stall", "blocked", "token_blocked",
    "ring_util", "cycles", "offered", "accepted", "inflight", "measure_completed",
    "path_p0", "path_p1", "path_p2", "path_p3", "space_token_max",
    "hot_h_util", "hot_v_util", "arb_onset_cycles", "arb_token_wait_avg",
    "arb_token_wait_p99", "arb_q_changes", "frozen",
)


def worker_count(requested: int) -> int:
    n = os.cpu_count() or 1
    if requested > 0:
        return max(1, min(requested, n))
    return max(1, min(8, n))


def read_json(path: Path):
    try:
        return json.loads(path.read_text())
    except (OSError, json.JSONDecodeError):
        return None


def tuning_schemes():
    return [f"dist_i{itag}_e{etag}" for itag in ITAGS for etag in ETAGS]


def sim_scheme(scheme: str) -> str:
    if scheme.startswith("dist_i"):
        return "dist"
    return scheme


def parse_tags(scheme: str):
    match = re.fullmatch(r"dist_i(\d+)_e(\d+)", scheme)
    if match:
        return int(match.group(1)), int(match.group(2))
    if scheme == "doc":
        return 1000000, 0
    if scheme in ("dist", "hybrid", "cma", "distcap", "cmaspace", "distspace"):
        return 64, 10
    return None, None


def cfg_name(scheme: str, endpoint: str) -> str:
    return scheme if endpoint == "thr" else f"{scheme}_cap"


def probe_list():
    thr = ["doc", "dist", "hybrid", "cma", "distcap"] + tuning_schemes()
    cap = ["doc", "dist", "cma", "distcap"] + tuning_schemes()
    return [(scheme, "thr") for scheme in thr] + [(scheme, "cap") for scheme in cap]


def run_probe(scheme: str, endpoint: str, multi=None, name=None):
    name = name or cfg_name(scheme, endpoint)
    cfg = (ART / "cfg" / name).resolve()
    out = (RUNS / f"probe_{name}").resolve()
    out.mkdir(parents=True, exist_ok=True)
    cmd = [
        sys.executable, str(HERE / "run_3ddram.py"),
        "--jobs", "8", "--mode", "probe", "--scheme", scheme, "--endpoint", endpoint,
        "--config", str(cfg), "--output", str(out),
    ]
    if multi:
        cmd += ["--multi-routes", multi]
    print(" ".join(cmd), flush=True)
    code = subprocess.call(cmd, cwd=str(REPO))
    if code != 0:
        raise RuntimeError(f"probe {name} exit {code}")


def ensure_binary(group="main"):
    RUNS.mkdir(parents=True, exist_ok=True)
    pairs = probe_list()
    if group == "space":
        run_probe("cmaspace", "thr")
        run_probe("distspace", "thr")
        run_probe("cmaspace", "cap")
        return max((ART / "build").glob("*/3ddram_soc_sim"), key=lambda p: p.stat().st_mtime)
    for scheme, endpoint in pairs:
        run_probe(scheme, endpoint)
    bins = list((ART / "build").glob("*/3ddram_soc_sim"))
    if not bins:
        raise RuntimeError("no simulator binary")
    return max(bins, key=lambda p: p.stat().st_mtime)


def run_name(kind, scheme, op, traffic=None, p=None, seed=1, variant="default",
             hotspot_vault=0, dst_cap=None, endpoint="thr"):
    if variant.startswith("w") and variant[1:].isdigit():
        name = f"{endpoint}_win_{variant}_cl_{scheme}_{op}_{traffic}"
    elif variant != "default":
        # Existing CMA sensitivity names omit the scheme. Space variants include it.
        sch = f"{scheme}_" if scheme in ("cmaspace", "distspace") else ""
        if kind == "ol":
            name = f"{endpoint}_sens_{variant}_ol_{sch}{op}_p{p:.2f}"
        else:
            name = f"{endpoint}_sens_{variant}_cl_{sch}{op}_{traffic}"
    elif kind == "ol":
        name = f"{endpoint}_ol_{scheme}_{op}_p{p:.2f}"
    else:
        name = f"{endpoint}_cl_{scheme}_{op}_{traffic}"
    if hotspot_vault:
        name += f"_v{hotspot_vault}"
    if dst_cap is not None:
        name += f"_n{dst_cap}"
    if seed != 1:
        name += f"_s{seed}"
    return name


def make_job(exe, scheme, kind, op, traffic, sources, p, seed, variant, overrides,
             hotspot_vault=0, dst_cap=None, endpoint="thr", window=32, cycles=None,
             cfg_name_override=None):
    name = run_name(kind, scheme, op, traffic, p, seed, variant, hotspot_vault, dst_cap, endpoint)
    out = (RUNS / name).resolve()
    cfg = (ART / "cfg" / (cfg_name_override or cfg_name(scheme, endpoint))).resolve()
    itag, etag = parse_tags(scheme)
    if kind == "ol":
        args = [
            "--op", op, "--open-loop", "--inject-prob", f"{p:.2f}",
            "--warmup", "2000", "--cycles", str(10000 if cycles is None else cycles),
        ]
        mode, traffic_name = "open", "uniform"
        sources_out, p_out = 0, p
    else:
        args = ["--op", op, "--txns", "512", "--window", str(window), "--cycles", "400000"]
        if traffic != "uniform":
            args += ["--traffic", "hotspot", "--hotspot-sources", str(sources)]
        mode = "closed"
        traffic_name = "hotspot" if traffic != "uniform" else "uniform"
        sources_out, p_out = sources, None
    if seed != 1:
        args += ["--inject-seed", str(seed)]
    if hotspot_vault:
        args += ["--hotspot-vault", str(hotspot_vault)]
    if dst_cap is not None:
        args += ["--dst-cap", str(dst_cap)]
    args += list(overrides)
    cmd = [
        str(exe), "--mode", "sim", "--config", str(cfg), "--output", str(out),
        "--scheme", sim_scheme(scheme),
    ] + args
    return {
        "name": name,
        "scheme": scheme,
        "endpoint": endpoint,
        "op": op,
        "mode": mode,
        "traffic": traffic_name,
        "sources": sources_out,
        "p": p_out,
        "seed": seed,
        "variant": variant,
        "overrides": list(overrides),
        "hotspot_vault": hotspot_vault,
        "dst_cap": dst_cap,
        "itag": itag,
        "etag": etag,
        "out": str(out),
        "cmd": cmd,
    }


def cl(exe, jobs, scheme, op, cases, seed=1, variant="default", overrides=(),
       dst_cap=None, endpoint="thr", window=32, cfg_name_override=None):
    for traffic, sources, vault in cases:
        jobs.append(make_job(
            exe, scheme, "cl", op, traffic, sources, None, seed, variant, overrides,
            hotspot_vault=vault, dst_cap=dst_cap, endpoint=endpoint, window=window,
            cfg_name_override=cfg_name_override,
        ))


def ol(exe, jobs, scheme, op, probs, seed=1, variant="default", overrides=(),
       dst_cap=None, endpoint="thr", cycles=None, cfg_name_override=None):
    for p in probs:
        jobs.append(make_job(
            exe, scheme, "ol", op, "uniform", 0, p, seed, variant, overrides,
            dst_cap=dst_cap, endpoint=endpoint, cycles=cycles,
            cfg_name_override=cfg_name_override,
        ))


def build_jobs(exe):
    jobs = []
    read_schemes = ["doc", "dist", "cma"] + tuning_schemes()
    for scheme in read_schemes:
        cl(exe, jobs, scheme, "read", READ_CASES)
    for cap in (2, 4, 8, 16):
        cl(exe, jobs, "distcap", "read", READ_CASES, dst_cap=cap)
    cl(exe, jobs, "cma", "read", READ_CASES, variant="flat", overrides=["--cma-flat", "1"])

    for scheme in ("doc", "dist", "cma"):
        cl(exe, jobs, scheme, "write", WRITE_CASES)
    cl(exe, jobs, "distcap", "write", WRITE_CASES, dst_cap=16)

    seed_schemes = (
        ("doc", None, "default", ()),
        ("dist", None, "default", ()),
        ("dist_i64_e0", None, "default", ()),
        ("distcap", 16, "default", ()),
        ("cma", None, "default", ()),
        ("cma", None, "flat", ("--cma-flat", "1")),
    )
    for seed in (3, 7):
        for scheme, cap, variant, flags in seed_schemes:
            cl(exe, jobs, scheme, "read", READ_CASES, seed=seed, variant=variant,
               overrides=flags, dst_cap=cap)

    for scheme in ("doc", "dist", "cma", "hybrid"):
        for op in ("read", "write"):
            ol(exe, jobs, scheme, op, PROBS)
    for op in ("read", "write"):
        ol(exe, jobs, "distcap", op, PROBS, dst_cap=16)
    for scheme, cap in (("dist", None), ("distcap", 16), ("cma", None)):
        ol(exe, jobs, scheme, "read", (0.50, 0.75, 1.00), seed=7, dst_cap=cap)

    for op in ("read", "write"):
        cl(exe, jobs, "hybrid", op, WRITE_CASES)

    for variant, flags in VARIANTS:
        cl(exe, jobs, "cma", "read", WRITE_CASES, variant=variant, overrides=flags)
        ol(exe, jobs, "cma", "read", (0.50, 0.75, 1.00), variant=variant, overrides=flags)

    for scheme, cap in (("doc", None), ("dist", None), ("dist_i64_e0", None), ("distcap", 16), ("cma", None)):
        cl(exe, jobs, scheme, "read", READ_CASES, dst_cap=cap, endpoint="cap")
        ol(exe, jobs, scheme, "read", (0.50, 1.00), dst_cap=cap, endpoint="cap")
    # Full dist grid and the missing local caps, only where the vault-46 claim is checked.
    cap_focus = tuple(case for case in READ_CASES if case[0] == "hot47")
    for scheme in tuning_schemes():
        if scheme == "dist_i64_e0":
            continue
        cl(exe, jobs, scheme, "read", cap_focus, endpoint="cap")
    for cap in (4, 8):
        cl(exe, jobs, "distcap", "read", cap_focus, dst_cap=cap, endpoint="cap")
    # Window perturbation for the seed-invariant hot47 cases.
    for window in (28, 36):
        for scheme, cap in (("dist_i256_e0", None), ("distcap", 16), ("cma", None)):
            cl(exe, jobs, scheme, "read", cap_focus, variant=f"w{window}", dst_cap=cap, window=window)
    return jobs


def build_space_jobs(exe):
    """CMA+space and distspace only. Does not repeat the main matrix."""
    jobs = []
    for scheme in ("cmaspace", "distspace"):
        for op in ("read", "write"):
            cl(exe, jobs, scheme, op, READ_CASES)
        # The stall watchdog is 20000 cycles without a completion. Open-loop
        # distspace freezes a few thousand cycles in, so the cap has to sit
        # past that gap. 40000 is the prototype's long-run length. cmaspace
        # stays on the 10000-cycle open-loop window.
        ol_cycles = 40000 if scheme == "distspace" else None
        for op in ("read", "write"):
            ol(exe, jobs, scheme, op, PROBS, cycles=ol_cycles)
    for seed in (3, 7):
        cl(exe, jobs, "cmaspace", "read", READ_CASES, seed=seed)
    hot47 = tuple(case for case in READ_CASES if case[0] == "hot47")
    for window in (28, 36):
        cl(exe, jobs, "cmaspace", "read", hot47, variant=f"w{window}", window=window)
    cap_cases = (
        ("uniform", 0, 0),
        ("hot24", 24, 0),
        ("hot47", 47, 0),
        ("hot47", 47, 46),
    )
    cl(exe, jobs, "cmaspace", "read", cap_cases, endpoint="cap")
    ol(exe, jobs, "cmaspace", "read", (0.50, 1.00), endpoint="cap")
    sens_cases = (
        ("uniform", 0, 0),
        ("hot24", 24, 0),
        ("hot47", 47, 0),
    )
    for variant, flags in (
        ("b3", ["--b-space", "3"]),
        ("b8", ["--b-space", "8"]),
        ("q2", ["--q-step", "2"]),
    ):
        cl(exe, jobs, "cmaspace", "read", sens_cases, variant=variant, overrides=flags)
        ol(exe, jobs, "cmaspace", "read", (1.00,), variant=variant, overrides=flags)
    return jobs


def is_done(out: Path) -> bool:
    if (out / "status.json").exists():
        return True
    summary = out / "summary.json"
    if not summary.exists():
        return False
    if read_json(summary) is None:
        summary.unlink()
        return False
    return True


def completed_from_log(text: str):
    comps = re.findall(r"\bcompleted (\d+)", text)
    if comps:
        return int(comps[-1])
    dones = re.findall(r"\bdone (\d+)", text)
    if dones:
        return int(dones[-1])
    return None


def execute(job, timeout):
    out = Path(job["out"])
    out.mkdir(parents=True, exist_ok=True)
    if is_done(out):
        status = read_json(out / "status.json") or {}
        return job["name"], status.get("exit_code", 0), True
    (out / "job.json").write_text(json.dumps(job, indent=2) + "\n")
    log_path = out / "sim.log"
    t0 = time.time()
    timed_out = False
    error = ""
    code = 1
    try:
        with log_path.open("w", buffering=1) as log:
            proc = subprocess.run(
                job["cmd"], cwd=str(out), stdout=log, stderr=subprocess.STDOUT, timeout=timeout,
            )
        code = proc.returncode
    except subprocess.TimeoutExpired:
        timed_out = True
        code = 124
    except OSError as exc:
        error = str(exc)
        code = 1
    log_text = log_path.read_text(errors="replace") if log_path.exists() else ""
    status = {
        "exit_code": code,
        "timed_out": timed_out,
        "elapsed_s": round(time.time() - t0, 3),
        "completed_log": completed_from_log(log_text),
        "error": error,
        "tail": log_text[-600:],
    }
    (out / "status.json").write_text(json.dumps(status, indent=2) + "\n")
    return job["name"], code, False


def infer_exit(summary, status):
    if status and "exit_code" in status:
        return status["exit_code"]
    if not summary:
        return None
    if summary.get("frozen") is True:
        return 5
    if summary.get("open_loop"):
        return 0
    return 0 if summary.get("completed", 0) >= FULL_TXNS else 3


def row_for(job):
    out = Path(job["out"])
    summary = read_json(out / "summary.json") or {}
    status = read_json(out / "status.json") or {}
    row = {
        "name": job["name"],
        "scheme": job["scheme"],
        "endpoint": job.get("endpoint", "thr"),
        "op": job["op"],
        "mode": job["mode"],
        "traffic": job["traffic"],
        "sources": job["sources"],
        "p": job["p"],
        "seed": job["seed"],
        "variant": job["variant"],
        "overrides": job["overrides"],
        "hotspot_vault": job.get("hotspot_vault", 0),
        "dst_cap": job.get("dst_cap"),
        "itag": job.get("itag"),
        "etag": job.get("etag"),
        "exit_code": infer_exit(summary, status),
        "timed_out": bool(status.get("timed_out")),
        "elapsed_s": status.get("elapsed_s"),
    }
    for key in SUMMARY_FIELDS:
        row[key] = summary.get(key)
    if row["completed"] is None:
        row["completed"] = status.get("completed_log")
    return row


def write_sweep(jobs):
    fresh = {job["name"]: row_for(job) for job in jobs}
    old = json.loads(SWEEP.read_text()) if SWEEP.exists() else []
    rows = []
    seen = set()
    for row in old:
        name = row.get("name")
        if name in fresh:
            rows.append(fresh[name])
            seen.add(name)
        else:
            rows.append(row)
            seen.add(name)
    for job in jobs:
        if job["name"] not in seen:
            rows.append(fresh[job["name"]])
    tmp = SWEEP.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(rows, indent=2) + "\n")
    tmp.replace(SWEEP)
    return rows


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--workers", type=int, default=0, help="process pool size (default min(8, nproc))")
    parser.add_argument("--timeout", type=int, default=DEFAULT_TIMEOUT, help="per-run wall seconds")
    parser.add_argument("--no-probe", action="store_true", help="reuse the newest binary and existing configs")
    parser.add_argument("--group", choices=("main", "space"), default="main",
                        help="main is the existing matrix; space adds cmaspace/distspace only")
    args = parser.parse_args()
    workers = worker_count(args.workers)
    print(f"workers {workers} nproc {os.cpu_count()} timeout {args.timeout}s group {args.group}", flush=True)
    if args.no_probe:
        bins = list((ART / "build").glob("*/3ddram_soc_sim"))
        if not bins:
            raise RuntimeError("no simulator binary")
        exe = max(bins, key=lambda p: p.stat().st_mtime)
    else:
        exe = ensure_binary(args.group)
    print(f"binary {exe}", flush=True)
    jobs = build_space_jobs(exe) if args.group == "space" else build_jobs(exe)
    names = [job["name"] for job in jobs]
    if len(names) != len(set(names)):
        dup = sorted({n for n in names if names.count(n) > 1})
        raise RuntimeError("duplicate job names: " + ", ".join(dup[:8]))
    pending = [job for job in jobs if not is_done(Path(job["out"]))]
    print(f"jobs {len(jobs)} pending {len(pending)} skip {len(jobs) - len(pending)}", flush=True)
    try:
        if pending:
            with ProcessPoolExecutor(max_workers=workers) as pool:
                futures = [pool.submit(execute, job, args.timeout) for job in pending]
                done_n = 0
                for fut in as_completed(futures):
                    name, code, skipped = fut.result()
                    done_n += 1
                    mark = "skip" if skipped else f"exit {code}"
                    print(f"[{done_n}/{len(pending)}] {name} {mark}", flush=True)
                    if done_n % 4 == 0:
                        write_sweep(jobs)
    finally:
        rows = write_sweep(jobs)
    bad = [r for r in rows if r["exit_code"] not in (0, None)]
    print(f"sweep rows {len(rows)} failed {len(bad)} -> {SWEEP}", flush=True)
    for row in bad:
        print(
            f"FAIL {row['name']} exit {row['exit_code']} completed {row['completed']} "
            f"timeout {row['timed_out']}",
            flush=True,
        )


if __name__ == "__main__":
    main()
