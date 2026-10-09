#!/usr/bin/env python3
"""P-0198 LLM-NoC traffic generator for tests/soc_sim.

Emits sourced, seeded run_soc.py jobs. Does not rank mechanisms.
CRRF is a real switch and is explicitly unavailable in this tree.
"""
from __future__ import annotations

import argparse
import csv
import json
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
RUN_SOC = REPO / "tests" / "soc_sim" / "run_soc.py"
CATALOG = json.loads((HERE / "catalog.json").read_text())
SEED = int(CATALOG["seed"]["value"])

BASELINES = {
    path.stem.replace("baseline_", ""): json.loads(path.read_text())
    for path in sorted((HERE / "configs").glob("baseline_*.json"))
}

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
        raise SystemExit("unknown baseline: " + baseline_id + " (none|srcfc|crrf)")
    return BASELINES[baseline_id]


def smoke_job(name: str, baseline_id: str, output_root: Path) -> dict:
    """Reduced-bbox closed-loop job. Not the 12+2 envelope."""
    spec = load_class(name)
    knobs = baseline_knobs(baseline_id)
    label = f"{name}_{baseline_id}"
    common = {
        "class": name,
        "baseline": baseline_id,
        "available": knobs.get("available", True),
        "label": label,
        "seed": SEED,
        "bbox": "smoke",
        "top_dies": 2,
        "stages": ["C"],
        "cycles": 20000,
        "outstanding": int(CATALOG["outstanding"]["smoke"]["value"]),
        "txns_per_pair": 1,
        "bytes_per_txn": int(CATALOG["chi_txn_bytes"]["value"]),
        "inject_seed": SEED,
        "op": spec["op"],
        "traffic_pattern": spec["pattern"],
        "collective_chunks": 1,
        "output": str(output_root / label),
        "crrf_note": None,
    }
    if not knobs.get("available", True):
        common["crrf_note"] = knobs.get("reason")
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
        common["collective_chunks"] = 4  # allgather is O(ranks^2); keep tiny
    elif name == "tp_reducescatter":
        common["collective_chunks"] = 32
    elif name == "moe_alltoall":
        common["collective_chunks"] = 1  # alltoall is O(ranks^2)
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


def collect_result(job: dict, returncode: int) -> dict:
    run_dir = Path(job["output"])
    summary = read_summary(run_dir)
    traffic = summary.get("traffic") or {}
    done = int(traffic.get("done") or 0)
    expected = int(traffic.get("expected_txns") or 0)
    abort = summary.get("abort_note") or ""
    incomplete = bool(abort) or (expected > 0 and done < expected) or returncode != 0
    return {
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
        "output": job["output"],
        "smoke_only": True,
    }


def run_job(job: dict) -> dict:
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
            "crrf_note": job.get("crrf_note") or BASELINES["crrf"]["reason"],
            "evaluated_today": BASELINES["crrf"]["evaluated_today"],
            "structural_hook_needed": BASELINES["crrf"]["structural_hook_needed"],
            "smoke_only": True,
        }
    cmd = run_soc_argv(job)
    print("+ " + " ".join(cmd), flush=True)
    code = subprocess.call(cmd, cwd=REPO)
    result = collect_result(job, code)
    result["command"] = cmd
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


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--list", action="store_true")
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--smoke", action="store_true", help="reduced-bbox jobs (2 top dies)")
    parser.add_argument("--run", action="store_true", help="exec run_soc.py (implies --smoke if no --class)")
    parser.add_argument("--class", dest="classes", action="append", default=[])
    parser.add_argument("--baselines", default="none,srcfc",
                        help="comma list: none,srcfc,crrf")
    parser.add_argument("--output", type=Path,
                        default=REPO / "out" / "p0198_llm_noc")
    parser.add_argument("--emit-cmd", action="store_true")
    args = parser.parse_args()

    if args.check:
        return check_formulas()
    if args.list:
        print("classes:", ", ".join(CATALOG["classes"]))
        print("baselines:", ", ".join(BASELINES))
        print("one-command:", one_command_help())
        return 0

    names = args.classes or list(SMOKE_CLASSES)
    baselines = [b.strip() for b in args.baselines.split(",") if b.strip()]
    output_root = args.output.resolve()
    output_root.mkdir(parents=True, exist_ok=True)

    planned = []
    for name in names:
        for baseline_id in baselines:
            planned.append(smoke_job(name, baseline_id, output_root))

    atomic = []
    for job in planned:
        atomic.extend(flatten_jobs(job))

    if args.emit_cmd or not args.run:
        for job in atomic:
            rec = {"job": {k: v for k, v in job.items() if k != "run_soc"},
                   "run_soc": job.get("run_soc")}
            if job.get("run_soc"):
                rec["command"] = run_soc_argv(job)
            else:
                rec["command"] = None
                rec["unavailable"] = True
            print(json.dumps(rec, ensure_ascii=False))
        if not args.run:
            return 0

    results = [run_job(job) for job in atomic]
    payload = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "seed": SEED,
        "smoke_only": True,
        "not_envelope": True,
        "bbox": "2 top dies + attached bottom; outstanding 16; txns_per_pair 1",
        "one_command": one_command_help(),
        "verify_originals": "run_soc.py calls verify_originals() on every build; locked include/src hashes unchanged",
        "results": results,
    }
    out = output_root / "smoke_results.json"
    out.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n")
    print("smoke results: " + str(out), flush=True)
    for row in results:
        print(
            f"{row.get('label')}: available={row.get('available')} "
            f"makespan={row.get('makespan_ns')} done={row.get('completed_txns')}/"
            f"{row.get('expected_txns')} collapsed_smoke={row.get('collapsed_smoke')} "
            f"rc={row.get('returncode')}",
            flush=True,
        )
    # CRRF rows are unavailable (rc 2) and must not fail the smoke of (a)/(b).
    hard = [r for r in results if r.get("available") and r.get("returncode") not in (0,)]
    return 1 if hard else 0


if __name__ == "__main__":
    raise SystemExit(main())
