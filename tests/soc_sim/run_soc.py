#!/usr/bin/env python3
"""Build the reconstructed 12-top + 2-bottom SoC harness and run stages A/B/C."""
import argparse
import datetime
import hashlib
import json
import os
from pathlib import Path
import shutil
import signal
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
WRAPPER = REPO / "tests/esl_wrapper"
ARTIFACTS = REPO / "artifacts/soc_sim"
OUT_ROOT = REPO / "out"
sys.path.insert(0, str(WRAPPER))
from prepare_boost import prepare  # noqa: E402


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def verify_originals():
    manifest = json.loads((REPO / "provenance/esl-2026-09-15.json").read_text())
    hashes = {item["path"]: sha(REPO / item["path"]) for item in manifest["files"]}
    bad = [item["path"] for item in manifest["files"] if hashes[item["path"]] != item["sha256"]]
    if bad:
        raise RuntimeError("Original source differs from ZIP baseline: " + ", ".join(bad))
    return hashes


def bounded(command, cwd, log_path, timeout=600, env=None):
    log_path.parent.mkdir(parents=True, exist_ok=True)
    with log_path.open("w") as log:
        process = subprocess.Popen(command, cwd=cwd, stdout=log, stderr=subprocess.STDOUT,
                                   env=env, start_new_session=True)
        try:
            return process.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            os.killpg(process.pid, signal.SIGKILL)
            process.wait()
            log.write("\nSoC wall-clock timeout.\n")
            return 124


def sanitizer_env(base=None):
    env = dict(base or os.environ)
    env["ASAN_OPTIONS"] = "detect_leaks=0:halt_on_error=1:abort_on_error=1"
    env["UBSAN_OPTIONS"] = "halt_on_error=1:abort_on_error=1:print_stacktrace=0"
    return env


def generate_config(output: Path, flow: str):
    code = subprocess.call([sys.executable, str(HERE / "gen_config.py"),
                            "--output", str(output), "--flow-control", flow])
    if code:
        raise RuntimeError("gen_config.py failed")
    mux = {
        "rx_tx_buffer": 5,
        "pipe": 20,
        "resource_pool_size": 2048,
        "interleave_size": 512,
        "afifo_latency": 6,
        "afifo_depth": 15,
    }
    (output / "mux3dio.cfg").write_text(json.dumps(mux, indent=2) + "\n")
    return mux


def build(sanitize: bool, jobs: int):
    originals = verify_originals()
    lock = json.loads((WRAPPER / "dependencies.json").read_text())
    for name, entry in lock.items():
        marker = REPO / "artifacts/esl_wrapper/deps" / name / ".source_sha256"
        if not marker.exists() or marker.read_text().strip() != entry["sha256"]:
            raise RuntimeError("Dependency missing; run python3 tests/esl_wrapper/bootstrap.py: " + name)
    compiler = shutil.which("clang++")
    if not compiler:
        raise RuntimeError("clang++ is required")
    version = subprocess.check_output([compiler, "--version"], text=True).strip()
    overlay, boost_profile = prepare()
    flags = [
        "-std=c++17", "-O1", "-g", "-fno-omit-frame-pointer", "-ferror-limit=12",
        "-Wno-deprecated-declarations", "-Wno-reorder", "-DFMT_HEADER_ONLY=1",
        "-D_LIBCPP_ENABLE_CXX17_REMOVED_UNARY_BINARY_FUNCTION",
        "-DOSCI", "-DRING_PERF", "-DRING_DEBUG", "-DCONNECT_KISDON_TILE=0",
        "-DENHANCE_RING_1=0", "-DENHANCE_RING_2=0",
        "-I" + str(HERE / "platform"),
        "-I" + str(WRAPPER / "compat"),
        "-I" + str(HERE),
        "-I" + str(REPO / "include"),
        "-isystem", str(overlay),
        "-isystem", str(REPO / "artifacts/esl_wrapper/deps/boost"),
        "-isystem", str(REPO / "artifacts/esl_wrapper/deps/spdlog/include"),
        "-isystem", str(REPO / "artifacts/esl_wrapper/deps/toml11"),
        "-include", str(HERE / "platform/prelude.h"),
    ]
    if sanitize:
        flags += ["-fsanitize=address,undefined", "-fno-sanitize-recover=all"]
    sources = sorted((REPO / "src").glob("*.cpp")) + [
        HERE / "soc.cpp", HERE / "soc_main.cpp",
    ]
    local_hashes = {str(p.relative_to(REPO)): sha(p)
                    for p in list(HERE.rglob("*"))
                    if p.is_file() and p.suffix in (".cpp", ".h", ".hpp", ".h++") and "__pycache__" not in p.parts}
    signature = hashlib.sha256(json.dumps(
        [originals, local_hashes, lock, boost_profile, version, flags], sort_keys=True).encode()).hexdigest()
    build_dir = ARTIFACTS / "build" / signature[:16]
    build_dir.mkdir(parents=True, exist_ok=True)
    executable = build_dir / "soc_sim"
    commands = []
    for source in sources:
        obj = build_dir / (source.stem + ".o")
        commands.append((source, obj, [compiler] + flags + ["-c", str(source), "-o", str(obj)]))

    def compile_one(item):
        source, obj, command = item
        if obj.exists():
            return source.name, 0
        log = build_dir / (source.stem + ".compile.log")
        code = bounded(command, REPO, log, timeout=180)
        print(("Built " if code == 0 else "FAILED ") + source.name, flush=True)
        return source.name, code

    with ThreadPoolExecutor(max_workers=jobs) as pool:
        results = list(pool.map(compile_one, commands))
    record = {
        "compiler": compiler, "compiler_version": version, "flags": flags,
        "source_hashes": originals, "local_hashes": local_hashes,
        "signature": signature, "compile_results": dict(results),
        "sanitize": sanitize, "boost_profile": boost_profile,
    }
    (build_dir / "build.json").write_text(json.dumps(record, indent=2) + "\n")
    failures = [name for name, code in results if code]
    if failures:
        raise RuntimeError("Compilation failed: " + ", ".join(failures) + "; logs: " + str(build_dir))
    if not executable.exists():
        command = [compiler] + flags + [str(item[1]) for item in commands] + ["-o", str(executable)]
        if bounded(command, REPO, build_dir / "link.log", timeout=180):
            raise RuntimeError("Link failed: " + str(build_dir / "link.log"))
    record["executable_sha256"] = sha(executable)
    (build_dir / "build.json").write_text(json.dumps(record, indent=2) + "\n")
    verify_originals()
    return executable, build_dir, record


def run_stage(exe, stage, config, run_dir, cycles, env, timeout, args):
    stage_dir = run_dir / stage
    stage_dir.mkdir(parents=True, exist_ok=True)
    command = [str(exe), "--mode", stage, "--config", str(config),
               "--output", str(stage_dir), "--cycles", str(cycles),
               "--outstanding", str(args.outstanding),
               "--op", args.op,
               "--txns-per-pair", str(args.txns_per_pair),
               "--bytes-per-txn", str(args.bytes_per_txn),
               "--sample-every", str(args.sample_every),
               "--top-dies", str(args.top_dies),
               "--flow-control", args.flow_control]
    code = bounded(command, stage_dir, stage_dir / "console.log", timeout=timeout, env=env)
    summary = {}
    if (stage_dir / "summary.json").exists():
        summary = json.loads((stage_dir / "summary.json").read_text())
    return {
        "stage": stage,
        "returncode": code,
        "summary": summary,
        "console": str((stage_dir / "console.log").relative_to(run_dir)),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--stages", nargs="+", choices=("A", "B", "C"), default=["A", "B", "C"])
    parser.add_argument("--output", type=Path)
    parser.add_argument("--jobs", type=int, default=8)
    parser.add_argument("--sanitize", action="store_true",
                        help="ASan/UBSan; off by default because TBridge.cpp:393 null-derefs RSP/DAT flit_addr")
    parser.add_argument("--no-sanitize", action="store_true", help="default; kept for compatibility")
    parser.add_argument("--flow-control", choices=("off", "on"), default="off")
    parser.add_argument("--op", choices=("read", "write"), default="read")
    parser.add_argument("--txns-per-pair", type=int, default=4)
    parser.add_argument("--bytes-per-txn", type=int, default=512)
    parser.add_argument("--sample-every", type=int, default=500)
    parser.add_argument("--top-dies", type=int, default=12)
    parser.add_argument("--outstanding", type=int, default=512)
    parser.add_argument("--cycles", type=int, default=200000)
    parser.add_argument("--timeout", type=int, default=7200)
    parser.add_argument("--build-only", action="store_true")
    args = parser.parse_args()
    if args.jobs < 1 or args.jobs > 16:
        parser.error("--jobs must be 1..16")
    if args.top_dies < 1 or args.top_dies > 12:
        parser.error("--top-dies must be 1..12")
    if args.txns_per_pair < 1:
        parser.error("--txns-per-pair must be >= 1")
    exe, build_dir, record = build(args.sanitize, args.jobs)
    if args.build_only:
        print("Build ready: " + str(exe))
        return 0
    now = datetime.datetime.now(datetime.timezone.utc)
    run_dir = (args.output or OUT_ROOT / now.strftime("%Y%m%dT%H%M%S%fZ")).resolve()
    run_dir.mkdir(parents=True, exist_ok=False)
    config = run_dir / "config"
    generate_config(config, args.flow_control)
    shutil.copy2(config / "assumptions.json", run_dir / "assumptions.json")
    env = sanitizer_env() if args.sanitize else dict(os.environ)
    timeouts = {"A": min(900, args.timeout), "B": args.timeout, "C": args.timeout}
    results = []
    for stage in args.stages:
        print("Running stage " + stage, flush=True)
        result = run_stage(exe, stage, config, run_dir, args.cycles, env, timeouts[stage], args)
        results.append(result)
        print(stage + ": rc=" + str(result["returncode"]), flush=True)
        if result["returncode"] not in (0,) and stage != "C":
            print("Stopping before later stages after " + stage, flush=True)
            break
    original_hashes = verify_originals()
    payload = {
        "command": sys.argv,
        "compiler": record["compiler_version"],
        "flags": record["flags"],
        "sanitize": args.sanitize,
        "no_sanitize_reason": "TBridge.cpp:393 binds a null flit_addr for device-injected RSP/DAT",
        "flow_control": args.flow_control,
        "op": args.op,
        "txns_per_pair": args.txns_per_pair,
        "bytes_per_txn": args.bytes_per_txn,
        "outstanding": args.outstanding,
        "top_dies": args.top_dies,
        "sample_every": args.sample_every,
        "original_hashes": original_hashes,
        "build": str(build_dir),
        "results": results,
        "originals_unchanged": True,
        "return_path": "HA chi_send DAT/RSP through bottom NoC; top-facing 3DIO remounted V-ring DOWN",
    }
    (run_dir / "run.json").write_text(json.dumps(payload, indent=2) + "\n")
    try:
        report_py = ARTIFACTS / "venv" / "bin" / "python"
        reporter = str(report_py) if report_py.exists() else sys.executable
        report = subprocess.call([reporter, str(HERE / "makespan_report.py"),
                                  str(run_dir), "--output", str(run_dir / "report.html")])
        payload["report_rc"] = report
        (run_dir / "run.json").write_text(json.dumps(payload, indent=2) + "\n")
    except Exception as exc:
        print("HTML report skipped: " + str(exc), flush=True)
    print("Run directory: " + str(run_dir), flush=True)
    return 0 if all(item["returncode"] == 0 for item in results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
