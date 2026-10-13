#!/usr/bin/env python3
"""P-0198 LLM-NoC traffic generator for tests/soc_sim.

Emits sourced, seeded run_soc.py jobs. Does not rank mechanisms.
CRRF is closed (see configs/baseline_crrf.json). No Snp KILL work.
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
RUN_SOC = REPO / "tests" / "soc_sim" / "run_soc.py"
CATALOG = json.loads((HERE / "catalog.json").read_text())
SEED = int(CATALOG["seed"]["value"])
# Extra seeds listed for P-0221. Closed-loop does not consume them (H-SMOKE-SEED-DEAD).
P0221_SEEDS = (20260903, 20260911, 20260923)
# Dest-shuffle 8-seed set used by the r2 audit and this wrap-up.
SHUFFLE_SEEDS = (20260903, 20260911, 20260923, 20260931,
                 20260941, 20260953, 20260967, 20260979)
# Single-root controls keep a root; ring/hier ignore it (H-RING-NEIGHBOR-RANK).
OPTION_A_CLASSES = (
    "tp_allreduce",
    "tp_allgather",
    "tp_reducescatter",
    "ring_allreduce",
    "ring_reducescatter",
    "ring_allgather",
    "hier_allreduce",
)
RINGISH = frozenset({
    "ring_allreduce", "ring_reducescatter", "ring_allgather", "hier_allreduce",
})
SINGLE_ROOT = frozenset({
    "tp_allreduce", "tp_allgather", "tp_reducescatter", "p2p_act",
    "mix_15_1", "counter_tiny_collective",
})
OPTION_A_ROOTS = (0, 5, 10)  # ring end / middle / die2 (H-ROOT-SWEEP)

from inject_wait import analyze_run, compact as inject_wait_compact  # noqa: E402

BASELINES = {
    path.stem.replace("baseline_", ""): json.loads(path.read_text())
    for path in sorted((HERE / "configs").glob("baseline_*.json"))
}

INFERENCE_CLASSES = (
    "kv_decode",
    "p2p_act",
    "weight_reread",
    "tp_allreduce",
    "tp_allgather",
    "tp_reducescatter",
    "moe_alltoall",
    "mix_15_1",
)

SMOKE_CLASSES = (
    "kv_decode",
    "p2p_act",
    "weight_reread",
    "tp_allreduce",
    "tp_allgather",
    "tp_reducescatter",
    "moe_alltoall",
    "mix_15_1",
    "counter_uniform_read",
    "counter_tiny_collective",
)


def chi_txns(nbytes: int) -> int:
    size = int(CATALOG["chi_txn_bytes"]["value"])
    return (int(nbytes) + size - 1) // size


def load_class(name: str) -> dict:
    try:
        return CATALOG["classes"][name]
    except KeyError as exc:
        raise SystemExit("unknown class: " + name) from exc


def baseline_knobs(baseline_id: str) -> dict:
    if baseline_id not in BASELINES:
        raise SystemExit("unknown baseline: " + baseline_id + " (" + ",".join(BASELINES) + ")")
    return BASELINES[baseline_id]


def job_env(job: dict) -> dict:
    env = os.environ.copy()
    knobs = job.get("run_soc") or {}
    env["SOC_SIM_ISSUE_ORDER"] = knobs.get("issue_order") or "arrival"
    env["SOC_SIM_DAT_MULTICAST"] = "1" if knobs.get("dat_multicast") else "0"
    env["SOC_SIM_DEST_SHUFFLE"] = "1" if job.get("dest_shuffle") else "0"
    env["SOC_SIM_LOAD_KIND"] = job.get("load_kind") or ""
    return env


def smoke_job(name: str, baseline_id: str, output_root: Path, seed: int | None = None,
              dest_shuffle: bool = False, outstanding: int | None = None,
              top_3dio_place: str = "aic_up_1x1", collective_root: int = 0,
              top_link_latency: int = 2) -> dict:
    """Reduced-bbox closed-loop job. Not the 12+2 envelope."""
    spec = load_class(name)
    knobs = baseline_knobs(baseline_id)
    seed = SEED if seed is None else int(seed)
    label = f"{name}_{baseline_id}_{top_3dio_place}"
    if dest_shuffle:
        label = f"{label}_shuf"
    if outstanding is not None and outstanding != int(CATALOG["outstanding"]["smoke"]["value"]):
        label = f"{label}_os{outstanding}"
    if name in SINGLE_ROOT or collective_root:
        label = f"{label}_r{collective_root}"
    if int(top_link_latency) != 2:
        label = f"{label}_lat{top_link_latency}"
    if seed != SEED:
        label = f"{label}_s{seed}"
    common = {
        "class": name,
        "baseline": baseline_id,
        "available": knobs.get("available", True),
        "label": label,
        "seed": seed,
        "bbox": "smoke",
        "top_dies": 2,
        "stages": ["C"],
        "cycles": 80000,  # 假设 H-SMOKE-CYCLES
        "outstanding": (
            int(outstanding) if outstanding is not None
            else int(CATALOG["outstanding"]["smoke"]["value"])
        ),
        "txns_per_pair": 1,  # 假设 H-SMOKE-BBOX
        "bytes_per_txn": int(CATALOG["chi_txn_bytes"]["value"]),
        "inject_seed": seed,
        "op": spec["op"],
        "traffic_pattern": spec["pattern"],
        "collective_chunks": 1,
        "load_kind": "",
        "dest_shuffle": bool(dest_shuffle),
        "top_3dio_place": top_3dio_place,
        "collective_root": int(collective_root),
        "top_link_latency": int(top_link_latency),
        "output": str(output_root / label),
        "closed_note": None,
    }
    if name == "kv_decode":
        common["load_kind"] = "kv_decode"
        common["txns_per_pair"] = 1  # H-KV-SMOKE-SCALE
    elif name == "weight_reread":
        # 假设 H-WEIGHT-SMOKE-SCALE: 4 cells/HA (140 GB ≫ one KV token).
        common["load_kind"] = "weight_reread"
        common["txns_per_pair"] = 4
    if knobs.get("closed") or not knobs.get("available", True):
        common["available"] = False
        common["closed_note"] = knobs.get("reason")
        common["run_soc"] = None
        return common
    run = dict(knobs["run_soc"])
    if name == "mix_15_1":
        # Sequential pair: large chunks=15 then small chunks=1 (15:1 size mix).
        large = dict(common)
        large["label"] = label + "_large"
        large["collective_chunks"] = 15
        large["output"] = str(output_root / large["label"])
        large["run_soc"] = run
        large["mix_role"] = "large"
        small = dict(common)
        small["label"] = label + "_small"
        small["collective_chunks"] = 1
        small["output"] = str(output_root / small["label"])
        small["run_soc"] = run
        small["mix_role"] = "small"
        return {"class": name, "baseline": baseline_id, "available": True, "parts": [large, small]}
    if name == "tp_allreduce":
        common["collective_chunks"] = 32  # 16384/512; smoke still 2 dies
    elif name == "p2p_act":
        common["collective_chunks"] = 32
    elif name == "tp_allgather":
        # 假设 H-AG-CHUNKS-4: derived 16384/512=32; smoke keeps 4 because O(N²).
        common["collective_chunks"] = 4
    elif name == "tp_reducescatter":
        common["collective_chunks"] = 32
    elif name == "moe_alltoall":
        # 假设 H-MOE-CHUNKS-1: derived 8192/512=16; smoke keeps 1 because O(N²).
        common["collective_chunks"] = 1
    elif name in RINGISH:
        # 假设 H-RING-CHUNK-512: one 512 B cell per rank chunk.
        common["collective_chunks"] = 1
    common["run_soc"] = run
    return common


def flatten_jobs(job) -> list:
    if "parts" in job:
        return list(job["parts"])
    return [job]


def run_soc_argv(job: dict) -> list:
    knobs = job["run_soc"]
    cmd = [
        sys.executable,
        str(RUN_SOC),
        "--no-sanitize",
        "--stages",
        *job["stages"],
        "--top-dies",
        str(job["top_dies"]),
        "--cycles",
        str(job["cycles"]),
        "--outstanding",
        str(job["outstanding"]),
        "--txns-per-pair",
        str(job["txns_per_pair"]),
        "--bytes-per-txn",
        str(job["bytes_per_txn"]),
        "--op",
        job["op"],
        "--traffic-pattern",
        job["traffic_pattern"],
        "--collective-chunks",
        str(job["collective_chunks"]),
        "--inject-seed",
        str(job["inject_seed"]),
        "--flow-control",
        knobs["flow_control"],
        "--fc-profile",
        knobs["fc_profile"],
        "--cc-scheme",
        knobs["cc_scheme"],
        "--output",
        job["output"],
        "--timeout",
        "1800",
    ]
    if knobs.get("itag_threshold") is not None:
        cmd.extend(["--itag-threshold", str(knobs["itag_threshold"])])
    if knobs.get("uturn_connect"):
        cmd.append("--uturn-connect")
    if knobs.get("leaf_tag"):
        cmd.extend(["--leaf-tag", str(knobs["leaf_tag"])])
    if knobs.get("insert_after_removal"):
        cmd.extend(["--insert-after-removal", str(knobs["insert_after_removal"])])
    if knobs.get("sub_rr"):
        cmd.append("--sub-rr")
    if job.get("top_3dio_place"):
        cmd.extend(["--top-3dio-place", str(job["top_3dio_place"])])
    if job.get("collective_root") is not None:
        cmd.extend(["--collective-root", str(job["collective_root"])])
    if job.get("top_link_latency") is not None:
        cmd.extend(["--top-link-latency", str(job["top_link_latency"])])
    return cmd


def makespan_ns(run_dir: Path) -> float:
    path = run_dir / "C" / "out" / "group_summary.csv"
    if not path.exists():
        return 0.0
    firsts, lasts = [], []
    with path.open() as fh:
        for row in csv.DictReader(fh):
            try:
                firsts.append(float(row.get("first_issue_ns") or 0))
                lasts.append(float(row.get("last_done_ns") or 0))
            except (TypeError, ValueError):
                continue
    if not firsts or not lasts:
        return 0.0
    return max(lasts) - min(firsts)


def read_summary(run_dir: Path) -> dict:
    path = run_dir / "C" / "summary.json"
    if not path.exists():
        return {}
    return json.loads(path.read_text())


def percentile(xs, p):
    if not xs:
        return None
    xs = sorted(xs)
    i = int(p / 100.0 * (len(xs) - 1))
    if i >= len(xs):
        i = len(xs) - 1
    return xs[i]


# tests/soc_sim/platform/Endpoint.h:18 kSimStepNs. Time base only.
SIM_STEP_NS = 0.2


def p99_txn_ns(run_dir: Path):
    """p99 txn completion latency (accepted→done), ns. Endpoint.h kSimStepNs."""
    path = run_dir / "C" / "out" / "events.csv"
    if not path.exists():
        return None
    lats = []
    with path.open() as fh:
        for row in csv.DictReader(fh):
            ev = row.get("event")
            try:
                if ev == "dat":
                    lats.append(float(row.get("dat_lat") or 0) * SIM_STEP_NS)
                elif ev == "rsp":
                    lats.append(float(row.get("rsp_lat") or 0) * SIM_STEP_NS)
            except (TypeError, ValueError):
                continue
    return percentile(lats, 99)


def group_p99_ns(run_dir: Path):
    """Per-group lat_p99 already in ns; return max (worst traffic-class member)."""
    path = run_dir / "C" / "out" / "group_summary.csv"
    if not path.exists():
        return None
    vals = []
    with path.open() as fh:
        for row in csv.DictReader(fh):
            try:
                vals.append(float(row.get("lat_p99") or 0))
            except (TypeError, ValueError):
                continue
    return max(vals) if vals else None


def eject_fail_counts(run_dir: Path) -> dict:
    occ = run_dir / "C" / "out" / "ring_occ.csv"
    inflight = 0
    if occ.exists():
        with occ.open() as fh:
            for row in csv.DictReader(fh):
                try:
                    inflight += int(row.get("eject_fail") or 0)
                except (TypeError, ValueError):
                    continue
    core = run_dir / "C" / "out" / "core_ring_counts.csv"
    lifetime = 0
    if core.exists():
        with core.open() as fh:
            for row in csv.DictReader(fh):
                try:
                    lifetime += int(row.get("eject_fail") or 0)
                except (TypeError, ValueError):
                    continue
    return {
        "eject_fail_inflight_snapshot": inflight,
        "eject_fail_lifetime_aic_coc_up": lifetime,
        "eject_fail_note": (
            "inflight is end-of-run highway flits (ring_occ.csv eject_failed_times); "
            "lifetime is m_outputFailCntList at AIC/COC UP (core_ring_counts.csv)"
        ),
    }


def collect_result(job: dict, returncode: int) -> dict:
    run_dir = Path(job["output"])
    summary = read_summary(run_dir)
    traffic = summary.get("traffic") or {}
    done = int(traffic.get("done") or 0)
    expected = int(traffic.get("expected_txns") or 0)
    abort = summary.get("abort_note") or ""
    incomplete = bool(abort) or (expected > 0 and done < expected) or returncode != 0
    rec = {
        "class": job["class"],
        "baseline": job["baseline"],
        "label": job["label"],
        "available": job.get("available", True),
        "returncode": returncode,
        "makespan_ns": makespan_ns(run_dir),
        "completed_txns": done,
        "expected_txns": expected,
        "g_soc_time": summary.get("g_soc_time"),
        "abort_note": abort,
        "collapsed_smoke": incomplete,
        "collapsed_definition": "H-SMOKE-COLLAPSE: done<expected or abort or nonzero rc; not load-curve collapse",
        "bbox": job.get("bbox"),
        "top_dies": job.get("top_dies"),
        "traffic_pattern": job.get("traffic_pattern"),
        "collective_chunks": job.get("collective_chunks"),
        "flow_control": (job.get("run_soc") or {}).get("flow_control"),
        "itag_threshold": (job.get("run_soc") or {}).get("itag_threshold", 64),
        "uturn_connect": bool((job.get("run_soc") or {}).get("uturn_connect")),
        "leaf_tag": (job.get("run_soc") or {}).get("leaf_tag", "on"),
        "insert_after_removal": (job.get("run_soc") or {}).get("insert_after_removal", "on"),
        "sub_rr": bool((job.get("run_soc") or {}).get("sub_rr")),
        "fc_profile": (job.get("run_soc") or {}).get("fc_profile"),
        "issue_order": (job.get("run_soc") or {}).get("issue_order", "arrival"),
        "dat_multicast": bool((job.get("run_soc") or {}).get("dat_multicast")),
        "dest_shuffle": bool(job.get("dest_shuffle")),
        "load_kind": job.get("load_kind") or "",
        "outstanding": job.get("outstanding"),
        "txns_per_pair": job.get("txns_per_pair"),
        "p99_txn_ns": p99_txn_ns(run_dir),
        "p99_group_max_ns": group_p99_ns(run_dir),
        "output": job["output"],
        "seed": job.get("seed"),
        "top_3dio_place": job.get("top_3dio_place"),
        "collective_root": job.get("collective_root"),
        "top_link_latency": job.get("top_link_latency"),
        "smoke_only": True,
    }
    rec.update(eject_fail_counts(run_dir))
    try:
        rec.update(inject_wait_compact(analyze_run(run_dir, write=True)))
    except Exception as exc:
        rec["inject_wait_error"] = str(exc)
    return rec


def job_already_done(job: dict) -> bool:
    summary = read_summary(Path(job["output"]))
    traffic = summary.get("traffic") or {}
    try:
        done = int(traffic.get("done") or 0)
        expected = int(traffic.get("expected_txns") or 0)
    except (TypeError, ValueError):
        return False
    return expected > 0 and done == expected


def run_job(job: dict) -> dict:
    if job.get("skip_done") and job.get("available", True) and job.get("run_soc") and job_already_done(job):
        rec = collect_result(job, 0)
        rec["skipped_done"] = True
        return rec
    if not job.get("available", True) or job.get("run_soc") is None:
        return {
            "class": job["class"],
            "baseline": job["baseline"],
            "label": job.get("label", job["class"] + "_" + job["baseline"]),
            "available": False,
            "returncode": 2,
            "makespan_ns": None,
            "completed_txns": None,
            "expected_txns": None,
            "collapsed_smoke": None,
            "closed_note": job.get("closed_note") or (BASELINES.get("crrf") or {}).get("reason"),
            "p99_txn_ns": None,
            "eject_fail_inflight_snapshot": None,
            "eject_fail_lifetime_aic_coc_up": None,
            "smoke_only": True,
        }
    cmd = run_soc_argv(job)
    env = job_env(job)
    print("+ " + " ".join(cmd), flush=True)
    print("+ env SOC_SIM_ISSUE_ORDER=" + env["SOC_SIM_ISSUE_ORDER"]
          + " SOC_SIM_DAT_MULTICAST=" + env["SOC_SIM_DAT_MULTICAST"]
          + " SOC_SIM_DEST_SHUFFLE=" + env["SOC_SIM_DEST_SHUFFLE"]
          + " SOC_SIM_LOAD_KIND=" + env["SOC_SIM_LOAD_KIND"], flush=True)
    code = subprocess.call(cmd, cwd=REPO, env=env)
    result = collect_result(job, code)
    result["command"] = cmd
    result["env"] = {
        "SOC_SIM_ISSUE_ORDER": env["SOC_SIM_ISSUE_ORDER"],
        "SOC_SIM_DAT_MULTICAST": env["SOC_SIM_DAT_MULTICAST"],
    }
    return result


def check_formulas() -> int:
    m = CATALOG["model_llama2_70b"]
    kv = 2 * m["n_layers"]["value"] * m["n_kv_heads"]["value"] * m["head_dim"]["value"] * m["dtype_bytes"]["value"]
    if kv != 327680:
        raise SystemExit(f"kv_bytes_per_token {kv} != 327680")
    if m["head_dim"]["value"] != m["dim"]["value"] // m["n_heads"]["value"]:
        raise SystemExit("head_dim mismatch")
    if chi_txns(327680) != 640:
        raise SystemExit("KV token CHI txns != 640")
    if chi_txns(16384) != 32:
        raise SystemExit("TP residual CHI txns != 32")
    mix = CATALOG["model_mixtral_8x7b"]
    moe = 1 * 1 * mix["dim"]["value"] * mix["dtype_bytes"]["value"]
    if moe != 8192:
        raise SystemExit("MoE AllToAll I != 8192")
    if CATALOG["classes"]["mix_15_1"]["message_bytes_large"] != 15 * CATALOG["chi_txn_bytes"]["value"]:
        raise SystemExit("15:1 large size is not 15*512")
    print("catalog formulas ok", flush=True)
    return 0


def one_command_help() -> str:
    return (
        "python3 workloads/p0198-llm-noc/generate.py --check && "
        "python3 workloads/p0198-llm-noc/generate.py --smoke --run --baselines none,srcfc"
    )


def arms_command_help() -> str:
    return (
        "python3 workloads/p0198-llm-noc/generate.py --smoke --run "
        "--baselines none,dat_mcast,itag_8,itag_16,itag_32,"
        "issue_arrival,issue_longest,issue_shortest,uturn,"
        "exp_srcfc,leaf_off,combo_exp_itag_8,combo_exp_itag_16,combo_exp_itag_32,"
        "sub_rr,iar_false,lib_all_on "
        "--class kv_decode --class p2p_act --class tp_allgather "
        "--class counter_tiny_collective"
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--list", action="store_true")
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--smoke", action="store_true", help="reduced-bbox jobs (2 top dies)")
    parser.add_argument("--run", action="store_true", help="exec run_soc.py (implies --smoke if no --class)")
    parser.add_argument("--class", dest="classes", action="append", default=[])
    parser.add_argument(
        "--baselines", default="none,srcfc",
        help="comma list of baseline_*.json ids",
    )
    parser.add_argument(
        "--seeds", default=str(SEED),
        help="comma list of inject seeds (catalog 20260903; extras 20260911,20260923 are H-SMOKE-SEED-DEAD)",
    )
    parser.add_argument("--output", type=Path,
                        default=REPO / "out" / "p0198_llm_noc")
    parser.add_argument("--emit-cmd", action="store_true")
    parser.add_argument("--dest-shuffle", action="store_true",
                        help="shuffle dest / collective cell→HA (consumes inject_seed)")
    parser.add_argument("--outstanding", type=int, default=None,
                        help="override closed-loop outstanding (default smoke 16)")
    parser.add_argument("--jobs", type=int, default=1,
                        help="parallel run_soc workers after one compile")
    parser.add_argument("--top-3dio-place", default="aic_up_1x1",
                        help="top 3DIO ConnectDev candidate, or comma list of candidates")
    parser.add_argument("--skip-done", action="store_true",
                        help="reuse a run dir whose summary already has done==expected")
    parser.add_argument("--roots", default=None,
                        help="comma list of collective roots for single-root arms "
                             "(default 0; option-A default 0,5,10)")
    parser.add_argument("--top-link-latency", type=int, default=2,
                        help="top-die Link CS latency (default 2; lat=1 is the deadlock probe)")
    parser.add_argument("--option-a", action="store_true",
                        help="captain 18:21: ring/hier collectives + root sweep 0/5/10")
    args = parser.parse_args()

    if args.check:
        return check_formulas()
    if args.list:
        live = [k for k, v in BASELINES.items() if v.get("available", True) and not v.get("closed")]
        closed = [k for k, v in BASELINES.items() if v.get("closed")]
        print("classes:", ", ".join(CATALOG["classes"]))
        print("baselines:", ", ".join(live))
        if closed:
            print("closed:", ", ".join(closed), "— CRRF is closed; no further effort.")
        print("one-command:", one_command_help())
        print("arms-smoke:", arms_command_help())
        return 0

    names = args.classes or (list(OPTION_A_CLASSES) if args.option_a else list(SMOKE_CLASSES))
    baselines = [b.strip() for b in args.baselines.split(",") if b.strip()]
    seeds = [int(s) for s in args.seeds.split(",") if s.strip()]
    places = [p.strip() for p in args.top_3dio_place.split(",") if p.strip()]
    if args.roots:
        roots = [int(s) for s in args.roots.split(",") if s.strip()]
    elif args.option_a:
        roots = list(OPTION_A_ROOTS)
    else:
        roots = [0]
    output_root = args.output.resolve()
    output_root.mkdir(parents=True, exist_ok=True)

    planned = []
    for place in places:
        for seed in seeds:
            for name in names:
                use_roots = [0] if name in RINGISH else roots
                for root in use_roots:
                    for baseline_id in baselines:
                        planned.append(smoke_job(
                            name, baseline_id, output_root, seed=seed,
                            dest_shuffle=args.dest_shuffle,
                            outstanding=args.outstanding,
                            top_3dio_place=place,
                            collective_root=root,
                            top_link_latency=args.top_link_latency))

    atomic = []
    for job in planned:
        for part in flatten_jobs(job):
            part["skip_done"] = bool(args.skip_done)
            atomic.append(part)

    if args.emit_cmd or not args.run:
        for job in atomic:
            rec = {"job": {k: v for k, v in job.items() if k != "run_soc"},
                   "run_soc": job.get("run_soc")}
            if job.get("run_soc"):
                rec["command"] = run_soc_argv(job)
                rec["env"] = {
                    "SOC_SIM_ISSUE_ORDER": (job.get("run_soc") or {}).get("issue_order", "arrival"),
                    "SOC_SIM_DAT_MULTICAST": "1" if (job.get("run_soc") or {}).get("dat_multicast") else "0",
                }
            else:
                rec["command"] = None
                rec["unavailable"] = True
            print(json.dumps(rec, ensure_ascii=False))
        if not args.run:
            return 0

    if args.jobs > 1:
        # Compile once so parallel workers share the exe.
        subprocess.call([
            sys.executable, str(RUN_SOC), "--no-sanitize", "--build-only",
        ], cwd=REPO)
        from concurrent.futures import ThreadPoolExecutor
        with ThreadPoolExecutor(max_workers=args.jobs) as pool:
            results = list(pool.map(run_job, atomic))
    else:
        results = [run_job(job) for job in atomic]
    payload = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "seed": seeds[0] if len(seeds) == 1 else seeds,
        "seeds": seeds,
        "smoke_only": True,
        "not_envelope": True,
        "bbox": "2 top dies + attached bottom; outstanding 16; txns_per_pair 1",
        "one_command": one_command_help(),
        "arms_command": arms_command_help(),
        "verify_originals": "run_soc.py calls verify_originals() on every build; locked include/src hashes unchanged",
        "results": results,
    }
    out = output_root / "smoke_results.json"
    out.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n")
    print("smoke results: " + str(out), flush=True)
    for row in results:
        print(
            f"{row.get('label')}: available={row.get('available')} "
            f"makespan={row.get('makespan_ns')} p99={row.get('p99_txn_ns')} "
            f"eject_fail_life={row.get('eject_fail_lifetime_aic_coc_up')} "
            f"eject_fail_snap={row.get('eject_fail_inflight_snapshot')} "
            f"done={row.get('completed_txns')}/{row.get('expected_txns')} "
            f"worst={row.get('worst_node_makespan_ns')} "
            f"wait_l/f={row.get('inject_wait_last_over_first')} "
            f"collapsed_smoke={row.get('collapsed_smoke')} rc={row.get('returncode')}",
            flush=True,
        )
    # Closed / unavailable rows (rc 2) must not fail the smoke of live arms.
    hard = [r for r in results if r.get("available") and r.get("returncode") not in (0,)]
    return 1 if hard else 0


if __name__ == "__main__":
    raise SystemExit(main())
