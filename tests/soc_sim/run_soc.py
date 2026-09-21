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


def write_fc_grid():
    """Baselines plus Rate x Credit x Spread on Dat-only FC (window 16 / timeout 64)."""
    jobs = [
        ("write_off", "off", {}),
        ("write_cur_r72_c4_s8_w64", "dat", {
            "rate": 72, "credit": 4, "spread": 8, "window": 64, "timeout": 128,
        }),
    ]
    for rate in (96, 104, 112):
        for credit in (1, 2):
            for spread in (3, 4):
                label = f"write_r{rate}_c{credit}_s{spread}"
                jobs.append((label, "dat", {
                    "rate": rate, "credit": credit, "spread": spread,
                    "window": 16, "timeout": 64,
                }))
    return jobs


def cc_compare_jobs():
    """26 write jobs: 2 baselines + 16 DBID + 8 deficit."""
    srcfc = {"rate": 112, "credit": 2, "spread": 3, "window": 16, "timeout": 64}
    jobs = [
        ("write_off", "off", {}, {"cc_scheme": "none"}),
        ("write_srcfc_r112_c2_s3", "dat", srcfc, {"cc_scheme": "srcfc"}),
    ]
    for depth in (4, 8, 16, 32):
        for policy in ("fcfs", "rr", "maxdef", "far"):
            jobs.append((
                f"write_dbid_d{depth}_{policy}", "off", {},
                {"cc_scheme": "dbid", "dbid_depth": depth, "dbid_policy": policy},
            ))
    for law in ("drr", "prop", "fixed"):
        for win in (16, 64):
            jobs.append((
                f"write_def_{law}_w{win}", "dat", srcfc,
                {"cc_scheme": "deficit", "deficit_law": law, "deficit_window": win,
                 "deficit_delay": 3, "deficit_bits": 6},
            ))
    jobs.append((
        "write_def_drr_w16_dly0", "dat", srcfc,
        {"cc_scheme": "deficit", "deficit_law": "drr", "deficit_window": 16,
         "deficit_delay": 0, "deficit_bits": 6},
    ))
    jobs.append((
        "write_def_drr_w16_dly21", "dat", srcfc,
        {"cc_scheme": "deficit", "deficit_law": "drr", "deficit_window": 16,
         "deficit_delay": 21, "deficit_bits": 6},
    ))
    return jobs


def soc_cc_jobs(dbid_read_depth=2):
    """10 full-SoC jobs: 5 schemes x read/write."""
    srcfc = {"rate": 112, "credit": 2, "spread": 3, "window": 16, "timeout": 64}
    schemes = [
        ("off", "off", {}, {"cc_scheme": "none"}),
        ("srcfc", "dat", srcfc, {"cc_scheme": "srcfc"}),
        ("dbid", "off", {}, {
            "cc_scheme": "dbid", "dbid_depth": 8, "dbid_policy": "fcfs",
            "dbid_read_depth": dbid_read_depth,
        }),
        ("def_drr", "dat", srcfc, {
            "cc_scheme": "deficit", "deficit_law": "drr", "deficit_window": 16,
            "deficit_delay": 3, "deficit_bits": 6, "deficit_side": "auto",
        }),
        ("def_fixed", "dat", srcfc, {
            "cc_scheme": "deficit", "deficit_law": "fixed", "deficit_window": 16,
            "deficit_delay": 3, "deficit_bits": 6, "deficit_side": "auto",
        }),
    ]
    jobs = []
    for op in ("read", "write"):
        for name, flow, fc, cc in schemes:
            jobs.append((f"{op}_{name}", op, flow, fc, cc))
    return jobs


def generate_config(output: Path, flow: str, top_3dio: str = "on", fc=None, op=None):
    command = [sys.executable, str(HERE / "gen_config.py"),
               "--output", str(output), "--flow-control", flow,
               "--top-3dio", top_3dio]
    # Write DAT is injected on top AIC; bottom Dat FC on 3DIO forwarding
    # livelocks full-SoC writes (write_srcfc froze at 1280/46080).
    if op == "write" and flow in ("dat", "req_dat"):
        command += ["--bottom-dat", "off"]
    for key, flag in (("rate", "--fc-rate"), ("credit", "--fc-credit"),
                      ("window", "--fc-window"), ("timeout", "--fc-timeout"),
                      ("spread", "--fc-spread"), ("level", "--fc-level")):
        if fc and fc.get(key) is not None:
            command += [flag, str(fc[key])]
    code = subprocess.call(command)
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
               "--flow-control", args.flow_control,
               "--target", args.target,
               "--l15-latency", str(args.l15_latency),
               "--cc-scheme", getattr(args, "cc_scheme", "none"),
               "--deficit-law", getattr(args, "deficit_law", "drr"),
               "--deficit-window", str(getattr(args, "deficit_window", 16)),
               "--deficit-bits", str(getattr(args, "deficit_bits", 6)),
               "--deficit-delay", str(getattr(args, "deficit_delay", 3)),
               "--dbid-depth", str(getattr(args, "dbid_depth", 8)),
               "--dbid-read-depth", str(getattr(args, "dbid_read_depth", 2)),
               "--dbid-policy", getattr(args, "dbid_policy", "fcfs"),
               "--deficit-side", getattr(args, "deficit_side", "auto"),
               "--cc-sample-stride", str(getattr(args, "cc_sample_stride", 25))]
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
    parser.add_argument("--stages", nargs="+", choices=("A", "B", "C", "T"), default=["A", "B", "C"])
    parser.add_argument("--output", type=Path)
    parser.add_argument("--jobs", type=int, default=8)
    parser.add_argument("--sanitize", action="store_true",
                        help="ASan/UBSan; off by default because TBridge.cpp:393 null-derefs RSP/DAT flit_addr")
    parser.add_argument("--no-sanitize", action="store_true", help="default; kept for compatibility")
    parser.add_argument("--flow-control", choices=("off", "on", "req", "dat", "req_dat"), default="off")
    parser.add_argument("--target", choices=("ha", "coc"), default="ha")
    parser.add_argument("--l15-latency", type=int, default=8)
    parser.add_argument("--top-3dio", choices=("on", "off"), default="on")
    parser.add_argument("--batch-top-die", action="store_true",
                        help="run read/write x FC off/req/req_dat on one top die targeting COC L1.5")
    parser.add_argument("--batch-write-fc-grid", action="store_true",
                        help="write-only Dat FC sweep: off, current 72/4/8, and Rate x Credit x Spread")
    parser.add_argument("--batch-cc-compare", action="store_true",
                        help="write-only congestion-control compare: srcfc / DBID / deficit")
    parser.add_argument("--batch-soc-cc", action="store_true",
                        help="full 12-top + 2-bottom read/write x 5 congestion schemes")
    parser.add_argument("--dbid-read-depth", type=int, default=2)
    parser.add_argument("--deficit-side", choices=("auto", "aic", "ha"), default="auto")
    parser.add_argument("--cc-sample-stride", type=int, default=25)
    parser.add_argument("--cc-scheme", choices=("none", "srcfc", "deficit", "dbid"), default="none")
    parser.add_argument("--deficit-law", choices=("drr", "prop", "fixed"), default="drr")
    parser.add_argument("--deficit-window", type=int, default=16)
    parser.add_argument("--deficit-bits", type=int, default=6)
    parser.add_argument("--deficit-delay", type=int, default=3)
    parser.add_argument("--dbid-depth", type=int, default=8)
    parser.add_argument("--dbid-policy", choices=("fcfs", "rr", "maxdef", "far", "sjf"), default="fcfs")
    parser.add_argument("--fc-rate", type=int)
    parser.add_argument("--fc-credit", type=int)
    parser.add_argument("--fc-window", type=int)
    parser.add_argument("--fc-timeout", type=int)
    parser.add_argument("--fc-spread", type=int)
    parser.add_argument("--fc-level", type=str)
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
    if args.batch_top_die or args.batch_write_fc_grid or args.batch_cc_compare:
        args.target = "coc"
    if args.batch_write_fc_grid or args.batch_cc_compare:
        args.op = "write"
    if args.batch_cc_compare:
        args.txns_per_pair = 64
        args.bytes_per_txn = 512
        args.outstanding = 64
        args.sample_every = 100
    if args.batch_soc_cc:
        args.target = "ha"
        args.top_dies = 12
        args.top_3dio = "on"
        args.txns_per_pair = 4
        args.bytes_per_txn = 512
        args.outstanding = 512
        args.sample_every = 400
        if args.cycles == 200000:
            args.cycles = 800000
        if args.stages == ["A", "B", "C"]:
            args.stages = ["C"]
    if args.target == "coc":
        if args.stages == ["A", "B", "C"]:
            args.stages = ["T"]
        if args.top_3dio == "on":
            args.top_3dio = "off"
    exe, build_dir, record = build(args.sanitize, args.jobs)
    if args.build_only:
        print("Build ready: " + str(exe))
        return 0
    now = datetime.datetime.now(datetime.timezone.utc)
    run_dir = (args.output or OUT_ROOT / now.strftime("%Y%m%dT%H%M%S%fZ")).resolve()
    run_dir.mkdir(parents=True, exist_ok=False)
    env = sanitizer_env() if args.sanitize else dict(os.environ)
    timeouts = {"A": min(900, args.timeout), "B": args.timeout, "C": args.timeout, "T": args.timeout}
    original_hashes = verify_originals()

    def write_payload(path, extra, results):
        payload = {
            "command": sys.argv,
            "compiler": record["compiler_version"],
            "flags": record["flags"],
            "sanitize": args.sanitize,
            "no_sanitize_reason": "TBridge.cpp:393 binds a null flit_addr for device-injected RSP/DAT",
            "flow_control": extra.get("flow_control", args.flow_control),
            "cc_scheme": extra.get("cc_scheme", getattr(args, "cc_scheme", "none")),
            "deficit_law": extra.get("deficit_law", getattr(args, "deficit_law", "drr")),
            "deficit_window": extra.get("deficit_window", getattr(args, "deficit_window", 16)),
            "deficit_bits": extra.get("deficit_bits", getattr(args, "deficit_bits", 6)),
            "deficit_delay": extra.get("deficit_delay", getattr(args, "deficit_delay", 3)),
            "dbid_depth": extra.get("dbid_depth", getattr(args, "dbid_depth", 8)),
            "dbid_read_depth": extra.get("dbid_read_depth", getattr(args, "dbid_read_depth", 2)),
            "dbid_policy": extra.get("dbid_policy", getattr(args, "dbid_policy", "fcfs")),
            "deficit_side": extra.get("deficit_side", getattr(args, "deficit_side", "auto")),
            "cc_sample_stride": extra.get("cc_sample_stride", getattr(args, "cc_sample_stride", 25)),
            "fc": extra.get("fc", {}),
            "op": extra.get("op", args.op),
            "target": extra.get("target", args.target),
            "l15_latency": args.l15_latency,
            "top_3dio": args.top_3dio,
            "txns_per_pair": args.txns_per_pair,
            "bytes_per_txn": args.bytes_per_txn,
            "outstanding": args.outstanding,
            "top_dies": args.top_dies,
            "sample_every": args.sample_every,
            "original_hashes": original_hashes,
            "build": str(build_dir),
            "results": results,
            "originals_unchanged": True,
            "return_path": extra.get("return_path", "COC L1.5 on the same top die" if args.target == "coc"
                                     else "HA chi_send DAT/RSP through bottom NoC"),
        }
        payload.update(extra)
        (path / "run.json").write_text(json.dumps(payload, indent=2) + "\n")
        return payload

    def emit_report(path, extra_args=None):
        try:
            report_py = ARTIFACTS / "venv" / "bin" / "python"
            reporter = str(report_py) if report_py.exists() else sys.executable
            cmd = [reporter, str(HERE / "makespan_report.py"), str(path),
                   "--output", str(path / "report.html")]
            if extra_args:
                cmd.extend(extra_args)
            return subprocess.call(cmd)
        except Exception as exc:
            print("HTML report skipped: " + str(exc), flush=True)
            return 1

    if args.batch_top_die:
        labeled = []
        all_ok = True
        for op in ("read", "write"):
            for flow in ("off", "req", "req_dat"):
                label = f"{op}_{flow}"
                child = run_dir / label
                child.mkdir(parents=True, exist_ok=False)
                config = child / "config"
                generate_config(config, flow, args.top_3dio)
                shutil.copy2(config / "assumptions.json", child / "assumptions.json")
                args.op = op
                args.flow_control = flow
                print("Running " + label, flush=True)
                result = run_stage(exe, "T", config, child, args.cycles, env, timeouts["T"], args)
                print(label + ": rc=" + str(result["returncode"]), flush=True)
                write_payload(child, {"op": op, "flow_control": flow, "target": "coc"}, [result])
                labeled.append((label, child))
                if result["returncode"] != 0:
                    all_ok = False
        extra = []
        key_map = {
            "read_off": "--read-off", "read_req": "--read-req", "read_req_dat": "--read-req-dat",
            "write_off": "--write-off", "write_req": "--write-req", "write_req_dat": "--write-req-dat",
        }
        for label, child in labeled:
            extra += [key_map[label], str(child)]
        payload = write_payload(run_dir, {"target": "coc", "batch": [str(p) for _, p in labeled]}, [])
        payload["report_rc"] = emit_report(run_dir, extra)
        (run_dir / "run.json").write_text(json.dumps(payload, indent=2) + "\n")
        print("Run directory: " + str(run_dir), flush=True)
        return 0 if all_ok else 1

    if args.batch_write_fc_grid:
        labeled = []
        all_ok = True
        extra = ["--grid"]
        for label, flow, fc in write_fc_grid():
            child = run_dir / label
            child.mkdir(parents=True, exist_ok=False)
            config = child / "config"
            generate_config(config, flow, args.top_3dio, fc)
            shutil.copy2(config / "assumptions.json", child / "assumptions.json")
            args.op = "write"
            args.flow_control = flow
            print("Running " + label, flush=True)
            result = run_stage(exe, "T", config, child, args.cycles, env, timeouts["T"], args)
            print(label + ": rc=" + str(result["returncode"]), flush=True)
            write_payload(child, {"op": "write", "flow_control": flow, "target": "coc",
                                  "fc": fc, "label": label}, [result])
            labeled.append((label, child))
            extra += ["--run", f"{label}={child}"]
            if result["returncode"] != 0:
                all_ok = False
        payload = write_payload(run_dir, {
            "target": "coc", "op": "write", "batch": [str(p) for _, p in labeled],
            "grid": [item[0] for item in labeled],
        }, [])
        payload["report_rc"] = emit_report(run_dir, extra)
        (run_dir / "run.json").write_text(json.dumps(payload, indent=2) + "\n")
        print("Run directory: " + str(run_dir), flush=True)
        return 0 if all_ok else 1

    if args.batch_cc_compare:
        labeled = []
        all_ok = True
        extra = ["--cc"]
        for label, flow, fc, cc in cc_compare_jobs():
            child = run_dir / label
            child.mkdir(parents=True, exist_ok=False)
            config = child / "config"
            generate_config(config, flow, args.top_3dio, fc)
            shutil.copy2(config / "assumptions.json", child / "assumptions.json")
            args.op = "write"
            args.flow_control = flow
            args.cc_scheme = cc.get("cc_scheme", "none")
            args.deficit_law = cc.get("deficit_law", "drr")
            args.deficit_window = cc.get("deficit_window", 16)
            args.deficit_bits = cc.get("deficit_bits", 6)
            args.deficit_delay = cc.get("deficit_delay", 3)
            args.dbid_depth = cc.get("dbid_depth", 8)
            args.dbid_policy = cc.get("dbid_policy", "fcfs")
            print("Running " + label, flush=True)
            result = run_stage(exe, "T", config, child, args.cycles, env, timeouts["T"], args)
            print(label + ": rc=" + str(result["returncode"]), flush=True)
            payload_extra = {
                "op": "write", "flow_control": flow, "target": "coc",
                "fc": fc, "label": label,
            }
            payload_extra.update(cc)
            write_payload(child, payload_extra, [result])
            labeled.append((label, child))
            extra += ["--run", f"{label}={child}"]
            if result["returncode"] != 0:
                all_ok = False
        payload = write_payload(run_dir, {
            "target": "coc", "op": "write",
            "batch": [str(p) for _, p in labeled],
            "cc_compare": [item[0] for item in labeled],
        }, [])
        payload["report_rc"] = emit_report(run_dir, extra)
        (run_dir / "run.json").write_text(json.dumps(payload, indent=2) + "\n")
        print("Run directory: " + str(run_dir), flush=True)
        return 0 if all_ok else 1

    if args.batch_soc_cc:
        labeled = []
        all_ok = True
        extra = ["--soc"]
        for label, op, flow, fc, cc in soc_cc_jobs(getattr(args, "dbid_read_depth", 2)):
            child = run_dir / label
            child.mkdir(parents=True, exist_ok=False)
            config = child / "config"
            generate_config(config, flow, args.top_3dio, fc, op)
            shutil.copy2(config / "assumptions.json", child / "assumptions.json")
            args.op = op
            args.flow_control = flow
            args.cc_scheme = cc.get("cc_scheme", "none")
            args.deficit_law = cc.get("deficit_law", "drr")
            args.deficit_window = cc.get("deficit_window", 16)
            args.deficit_bits = cc.get("deficit_bits", 6)
            args.deficit_delay = cc.get("deficit_delay", 3)
            args.deficit_side = cc.get("deficit_side", "auto")
            args.dbid_depth = cc.get("dbid_depth", 8)
            args.dbid_read_depth = cc.get("dbid_read_depth", args.dbid_read_depth)
            args.dbid_policy = cc.get("dbid_policy", "fcfs")
            print("Running " + label, flush=True)
            result = run_stage(exe, "C", config, child, args.cycles, env, timeouts["C"], args)
            print(label + ": rc=" + str(result["returncode"]), flush=True)
            payload_extra = {
                "op": op, "flow_control": flow, "target": "ha",
                "fc": fc, "label": label,
            }
            payload_extra.update(cc)
            write_payload(child, payload_extra, [result])
            labeled.append((label, child))
            extra += ["--run", f"{label}={child}"]
            if result["returncode"] != 0:
                all_ok = False
        payload = write_payload(run_dir, {
            "target": "ha", "batch": [str(p) for _, p in labeled],
            "soc_cc": [item[0] for item in labeled],
        }, [])
        payload["report_rc"] = emit_report(run_dir, extra)
        (run_dir / "run.json").write_text(json.dumps(payload, indent=2) + "\n")
        print("Run directory: " + str(run_dir), flush=True)
        return 0 if all_ok else 1

    config = run_dir / "config"
    single_fc = {
        "rate": args.fc_rate, "credit": args.fc_credit, "window": args.fc_window,
        "timeout": args.fc_timeout, "spread": args.fc_spread, "level": args.fc_level,
    }
    generate_config(config, args.flow_control, args.top_3dio, single_fc, args.op)
    shutil.copy2(config / "assumptions.json", run_dir / "assumptions.json")
    results = []
    for stage in args.stages:
        print("Running stage " + stage, flush=True)
        result = run_stage(exe, stage, config, run_dir, args.cycles, env, timeouts[stage], args)
        results.append(result)
        print(stage + ": rc=" + str(result["returncode"]), flush=True)
        if result["returncode"] not in (0,) and stage != "C":
            print("Stopping before later stages after " + stage, flush=True)
            break
    payload = write_payload(run_dir, {"fc": single_fc}, results)
    payload["report_rc"] = emit_report(run_dir)
    (run_dir / "run.json").write_text(json.dumps(payload, indent=2) + "\n")
    print("Run directory: " + str(run_dir), flush=True)
    return 0 if all(item["returncode"] == 0 for item in results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
