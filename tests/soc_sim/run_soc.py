#!/usr/bin/env python3
"""Build the reconstructed 12-top + 2-bottom SoC harness and run stages A/B/C."""
import argparse
import copy
import datetime
import hashlib
import json
import os
from pathlib import Path
import shutil
import signal
import subprocess
import sys
import time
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
    patch_path = REPO / "provenance/esl-2026-09-22-tagext.json"
    patched = {}
    if patch_path.exists():
        patch = json.loads(patch_path.read_text())
        patched = {item["path"]: item["sha256"] for item in patch["files"]}
    bad = []
    for item in manifest["files"]:
        got = hashes[item["path"]]
        if item["path"] in patched:
            if got != patched[item["path"]]:
                bad.append(item["path"] + " tagext")
        elif got != item["sha256"]:
            bad.append(item["path"])
    if bad:
        raise RuntimeError("Original source differs from the locked baseline: " + ", ".join(bad))
    return hashes


def bounded(command, cwd, log_path, timeout=600, env=None, progress_path=None, stall_timeout=None):
    log_path.parent.mkdir(parents=True, exist_ok=True)
    with log_path.open("w") as log:
        process = subprocess.Popen(command, cwd=cwd, stdout=log, stderr=subprocess.STDOUT,
                                   env=env, start_new_session=True)
        started = time.monotonic()
        last_progress = started
        last_mtime = None
        while True:
            try:
                return process.wait(timeout=min(10, max(1, timeout)))
            except subprocess.TimeoutExpired:
                now = time.monotonic()
                if progress_path:
                    try:
                        mtime = Path(progress_path).stat().st_mtime_ns
                        if mtime != last_mtime:
                            last_mtime = mtime
                            last_progress = now
                    except FileNotFoundError:
                        pass
                hard_timeout = now - started >= timeout
                stalled = bool(stall_timeout and progress_path and
                               now - last_progress >= stall_timeout)
                if hard_timeout or stalled:
                    os.killpg(process.pid, signal.SIGKILL)
                    process.wait()
                    reason = "no-progress watchdog" if stalled else "wall-clock timeout"
                    log.write(f"\nSoC {reason}.\n")
                    return 125 if stalled else 124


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


def generate_config(output: Path, flow: str, top_3dio: str = "on", fc=None, op=None,
                    etag_reserve_cycle=10, itag_threshold=100,
                    bottom_reserved_slots="off", bottom_reserved_slot_num=1,
                    ctrl=None):
    command = [sys.executable, str(HERE / "gen_config.py"),
               "--output", str(output), "--flow-control", flow,
               "--top-3dio", top_3dio]
    # Write DAT is injected on top AIC; bottom Dat FC on 3DIO forwarding
    # livelocks full-SoC writes (write_srcfc froze at 1280/46080).
    if op == "write" and flow in ("dat", "req_dat"):
        command += ["--bottom-dat", "off"]
    command += [
        "--etag-reserve-cycle", str(etag_reserve_cycle),
        "--itag-threshold", str(itag_threshold),
        "--bottom-reserved-slots", bottom_reserved_slots,
        "--bottom-reserved-slot-num", str(bottom_reserved_slot_num),
        "--itag-policy", str((ctrl or {}).get("itag_policy", "fixed")),
        "--itag-max-tags", str((ctrl or {}).get("itag_max_tags", 1)),
        "--itag-age-boost", str((ctrl or {}).get("itag_age_boost", 4)),
        "--itag-window", str((ctrl or {}).get("itag_window", 64)),
        "--itag-thr-min", str((ctrl or {}).get("itag_thr_min", 1)),
        "--etag-max-slots", str((ctrl or {}).get("etag_max_slots", 1)),
        "--etag-fc-level", str((ctrl or {}).get("etag_fc_level", "1 2 4 8")),
    ]
    if (ctrl or {}).get("etag_fc"):
        command.append("--etag-fc")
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
    local_hashes.update({
        str(p.relative_to(REPO)): sha(p)
        for p in (WRAPPER / "compat").rglob("*")
        if p.is_file() and p.suffix in (".h", ".hpp", ".h++")
    })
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
               "--traffic-pattern", getattr(args, "traffic_pattern", "uniform"),
               "--collective-root", str(getattr(args, "collective_root", 0)),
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
               "--deficit-min-rate", str(getattr(args, "deficit_min_rate", 0.25)),
               "--cc-target", str(getattr(args, "cc_target", 0.20)),
               "--cc-alpha", str(getattr(args, "cc_alpha", 0.25)),
               "--cc-beta", str(getattr(args, "cc_beta", 0.75)),
               "--cc-additive", str(getattr(args, "cc_additive", 0.05)),
               "--dbid-depth", str(getattr(args, "dbid_depth", 8)),
               "--dbid-read-depth", str(getattr(args, "dbid_read_depth", 2)),
               "--dbid-min-depth", str(getattr(args, "dbid_min_depth", 1)),
               "--dbid-max-depth", str(getattr(args, "dbid_max_depth", 32)),
               "--dbid-policy", getattr(args, "dbid_policy", "fcfs"),
               "--deficit-side", getattr(args, "deficit_side", "auto"),
               "--bottom-dat-cap", str(getattr(args, "bottom_dat_cap", 96)),
               "--cc-sample-stride", str(getattr(args, "cc_sample_stride", 25)),
               "--inject-prob", str(getattr(args, "inject_prob", 1.0)),
               "--inject-seed", str(getattr(args, "inject_seed", 1)),
               "--itag-policy", getattr(args, "itag_policy", "fixed"),
               "--itag-max-tags", str(getattr(args, "itag_max_tags", 1)),
               "--itag-window", str(getattr(args, "itag_window", 64)),
               "--itag-thr-min", str(getattr(args, "itag_thr_min", 1)),
               "--itag-age-boost", str(getattr(args, "itag_age_boost", 4)),
               "--etag-max-slots", str(getattr(args, "etag_max_slots", 1)),
               "--etag-fc-level", getattr(args, "etag_fc_level", "1 2 4 8")]
    if getattr(args, "open_loop", False):
        command.append("--open-loop")
    if getattr(args, "src_account", False):
        command.append("--src-account")
    if getattr(args, "etag_fc", False):
        command.append("--etag-fc")
    code = bounded(
        command, stage_dir, stage_dir / "console.log", timeout=timeout, env=env,
        progress_path=stage_dir / "out" / "heartbeat.txt",
        stall_timeout=min(timeout, 900))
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
    parser.add_argument("--batch-soc-sweep", action="store_true",
                        help="6-top + 1-bottom staged DBID/deficit/tag sweep")
    parser.add_argument("--batch-collective-pareto", action="store_true",
                        help="6-top uniform/collective congestion-control Pareto sweep")
    parser.add_argument("--batch-load-curve", action="store_true",
                        help="open-loop goodput versus injection probability")
    parser.add_argument("--batch-collapse-calib", action="store_true",
                        help="push the eight traffic patterns into the collapse region")
    parser.add_argument("--batch-collapse-pareto", action="store_true",
                        help="compare schemes on collapse-region traffic")
    parser.add_argument("--batch-tagext-regression", action="store_true",
                        help="assert default uniform off matches the pre-tagext tick baseline")
    parser.add_argument("--batch-workers", type=int, default=6)
    parser.add_argument("--dbid-read-depth", type=int, default=2)
    parser.add_argument("--deficit-side", choices=("auto", "aic", "ha"), default="auto")
    parser.add_argument("--cc-sample-stride", type=int, default=25)
    parser.add_argument(
        "--cc-scheme",
        choices=("none", "srcfc", "deficit", "dbid", "aimd", "hat", "ecn",
                 "adaptive_dbid", "age_dbid", "wdrr_dbid", "ecn_adaptive", "aimd_age",
                 "tagwin", "tagwdrr"),
        default="none")
    parser.add_argument("--deficit-law", choices=("drr", "prop", "fixed"), default="drr")
    parser.add_argument("--deficit-window", type=int, default=16)
    parser.add_argument("--deficit-bits", type=int, default=6)
    parser.add_argument("--deficit-delay", type=int, default=3)
    parser.add_argument("--deficit-min-rate", type=float, default=0.25)
    parser.add_argument("--cc-target", type=float, default=0.20)
    parser.add_argument("--cc-alpha", type=float, default=0.25)
    parser.add_argument("--cc-beta", type=float, default=0.75)
    parser.add_argument("--cc-additive", type=float, default=0.05)
    parser.add_argument("--dbid-depth", type=int, default=8)
    parser.add_argument("--dbid-min-depth", type=int, default=1)
    parser.add_argument("--dbid-max-depth", type=int, default=32)
    parser.add_argument("--dbid-policy",
                        choices=("fcfs", "rr", "maxdef", "far", "sjf", "age", "wdrr"),
                        default="fcfs")
    parser.add_argument("--fc-rate", type=int)
    parser.add_argument("--fc-credit", type=int)
    parser.add_argument("--fc-window", type=int)
    parser.add_argument("--fc-timeout", type=int)
    parser.add_argument("--fc-spread", type=int)
    parser.add_argument("--fc-level", type=str)
    parser.add_argument("--op", choices=("read", "write"), default="read")
    parser.add_argument("--traffic-pattern",
                        choices=("uniform", "broadcast", "gather", "reduce",
                                 "allgather", "allreduce", "alltoall"),
                        default="uniform")
    parser.add_argument("--collective-root", type=int, default=0)
    parser.add_argument("--txns-per-pair", type=int, default=4)
    parser.add_argument("--bytes-per-txn", type=int, default=512)
    parser.add_argument("--sample-every", type=int, default=500)
    parser.add_argument("--top-dies", type=int, default=12)
    parser.add_argument("--bottom-dat-cap", type=int, default=96)
    parser.add_argument("--etag-reserve-cycle", type=int, default=10)
    parser.add_argument("--itag-threshold", type=int, default=100)
    parser.add_argument("--open-loop", action="store_true")
    parser.add_argument("--src-account", action="store_true")
    parser.add_argument("--inject-prob", type=float, default=1.0)
    parser.add_argument("--inject-seed", type=int, default=1)
    parser.add_argument("--itag-policy", choices=("fixed", "age", "deficit"), default="fixed")
    parser.add_argument("--itag-max-tags", type=int, default=1)
    parser.add_argument("--itag-window", type=int, default=64)
    parser.add_argument("--itag-thr-min", type=int, default=1)
    parser.add_argument("--itag-age-boost", type=int, default=4)
    parser.add_argument("--etag-fc", action="store_true")
    parser.add_argument("--etag-max-slots", type=int, default=1)
    parser.add_argument("--etag-fc-level", default="1 2 4 8")
    parser.add_argument("--bottom-reserved-slots",
                        choices=("off", "rbrg", "dio", "both"), default="off")
    parser.add_argument("--bottom-reserved-slot-num", type=int, choices=(1, 2), default=1)
    parser.add_argument("--outstanding", type=int, default=512)
    parser.add_argument("--cycles", type=int, default=200000)
    parser.add_argument("--timeout", type=int, default=7200)
    parser.add_argument("--build-only", action="store_true")
    args = parser.parse_args()
    if args.jobs < 1 or args.jobs > 16:
        parser.error("--jobs must be 1..16")
    if args.batch_workers < 1 or args.batch_workers > 16:
        parser.error("--batch-workers must be 1..16")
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
    if args.batch_soc_sweep:
        args.target = "ha"
        args.top_dies = 6
        args.top_3dio = "on"
        args.txns_per_pair = 2
        args.bytes_per_txn = 512
        args.outstanding = 512
        args.sample_every = 400
        if args.cycles == 200000:
            args.cycles = 400000
        if args.stages == ["A", "B", "C"]:
            args.stages = ["C"]
    if args.batch_collective_pareto:
        args.target = "ha"
        args.top_dies = 6
        args.top_3dio = "on"
        args.txns_per_pair = 2
        args.bytes_per_txn = 512
        args.outstanding = 512
        args.sample_every = 200
        if args.cycles == 200000:
            args.cycles = 600000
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
    resume = run_dir.exists() and (
        args.batch_load_curve or args.batch_collapse_calib or args.batch_collapse_pareto)
    run_dir.mkdir(parents=True, exist_ok=resume)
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
            "deficit_min_rate": extra.get("deficit_min_rate", getattr(args, "deficit_min_rate", 0.25)),
            "cc_target": extra.get("cc_target", getattr(args, "cc_target", 0.20)),
            "cc_alpha": extra.get("cc_alpha", getattr(args, "cc_alpha", 0.25)),
            "cc_beta": extra.get("cc_beta", getattr(args, "cc_beta", 0.75)),
            "cc_additive": extra.get("cc_additive", getattr(args, "cc_additive", 0.05)),
            "dbid_depth": extra.get("dbid_depth", getattr(args, "dbid_depth", 8)),
            "dbid_read_depth": extra.get("dbid_read_depth", getattr(args, "dbid_read_depth", 2)),
            "dbid_min_depth": extra.get("dbid_min_depth", getattr(args, "dbid_min_depth", 1)),
            "dbid_max_depth": extra.get("dbid_max_depth", getattr(args, "dbid_max_depth", 32)),
            "dbid_policy": extra.get("dbid_policy", getattr(args, "dbid_policy", "fcfs")),
            "deficit_side": extra.get("deficit_side", getattr(args, "deficit_side", "auto")),
            "cc_sample_stride": extra.get("cc_sample_stride", getattr(args, "cc_sample_stride", 25)),
            "bottom_dat_cap": extra.get("bottom_dat_cap", getattr(args, "bottom_dat_cap", 96)),
            "etag_reserve_cycle": extra.get("etag_reserve_cycle", getattr(args, "etag_reserve_cycle", 10)),
            "itag_threshold": extra.get("itag_threshold", getattr(args, "itag_threshold", 100)),
            "bottom_reserved_slots": extra.get("bottom_reserved_slots",
                                                  getattr(args, "bottom_reserved_slots", "off")),
            "bottom_reserved_slot_num": extra.get("bottom_reserved_slot_num",
                                                     getattr(args, "bottom_reserved_slot_num", 1)),
            "fc": extra.get("fc", {}),
            "op": extra.get("op", args.op),
            "traffic_pattern": extra.get("traffic_pattern",
                                         getattr(args, "traffic_pattern", "uniform")),
            "collective_root": extra.get("collective_root",
                                         getattr(args, "collective_root", 0)),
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
            "originals_unchanged": not (REPO / "provenance/esl-2026-09-22-tagext.json").exists(),
            "src_patch": "tagext-2026-09-22" if (REPO / "provenance/esl-2026-09-22-tagext.json").exists() else "",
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

    if (args.batch_load_curve or args.batch_collapse_calib or args.batch_collapse_pareto
            or args.batch_tagext_regression):
        from collapse_batch import run_mode
        return run_mode(args, exe, env, timeouts, run_dir, generate_config, run_stage,
                        write_payload, emit_report)

    if args.batch_collective_pareto:
        srcfc = {"rate": 112, "credit": 2, "spread": 3, "window": 16, "timeout": 64}
        patterns = [
            ("uniform_read", "uniform", "read", 384),
            ("uniform_write", "uniform", "write", 96),
            ("broadcast", "broadcast", "read", 384),
            ("gather", "gather", "read", 384),
            ("reduce", "reduce", "read", 384),
            ("allgather", "allgather", "read", 384),
            ("allreduce", "allreduce", "read", 384),
            ("alltoall", "alltoall", "read", 384),
        ]
        scheme_variants = [
            ("off", {"cc_scheme": "none"}),
            ("srcfc", {"cc_scheme": "srcfc", "flow_control": "dat", "fc": srcfc}),
            ("dbid", {"cc_scheme": "dbid", "dbid_depth": 8, "dbid_read_depth": 1}),
            ("deficit", {"cc_scheme": "deficit", "deficit_law": "fixed",
                         "deficit_window": 64, "flow_control": "dat", "fc": srcfc}),
            ("aimd_t10", {"cc_scheme": "aimd", "cc_target": 0.10,
                          "flow_control": "dat", "fc": srcfc}),
            ("aimd_t20", {"cc_scheme": "aimd", "cc_target": 0.20,
                          "flow_control": "dat", "fc": srcfc}),
            ("hat_t30", {"cc_scheme": "hat", "cc_target": 0.30,
                         "flow_control": "dat", "fc": srcfc}),
            ("hat_t50", {"cc_scheme": "hat", "cc_target": 0.50,
                         "flow_control": "dat", "fc": srcfc}),
            ("ecn_t10", {"cc_scheme": "ecn", "cc_target": 0.10,
                         "flow_control": "dat", "fc": srcfc}),
            ("ecn_t25", {"cc_scheme": "ecn", "cc_target": 0.25,
                         "flow_control": "dat", "fc": srcfc}),
            ("adbid_m8", {"cc_scheme": "adaptive_dbid", "dbid_max_depth": 8}),
            ("adbid_m32", {"cc_scheme": "adaptive_dbid", "dbid_max_depth": 32}),
            ("age_d4", {"cc_scheme": "age_dbid", "dbid_depth": 4,
                        "dbid_read_depth": 1}),
            ("age_d8", {"cc_scheme": "age_dbid", "dbid_depth": 8,
                        "dbid_read_depth": 2}),
            ("wdrr_d4", {"cc_scheme": "wdrr_dbid", "dbid_depth": 4,
                         "dbid_read_depth": 1}),
            ("wdrr_d8", {"cc_scheme": "wdrr_dbid", "dbid_depth": 8,
                         "dbid_read_depth": 2}),
            ("ecn_adbid", {"cc_scheme": "ecn_adaptive", "cc_target": 0.20,
                           "dbid_max_depth": 16, "flow_control": "dat", "fc": srcfc}),
            ("aimd_age", {"cc_scheme": "aimd_age", "cc_target": 0.15,
                          "dbid_depth": 8, "dbid_read_depth": 1,
                          "flow_control": "dat", "fc": srcfc}),
        ]
        jobs = []
        for pattern_label, traffic_pattern, op, cap in patterns:
            for variant, overrides in scheme_variants:
                item = {
                    "label": f"{pattern_label}_{variant}",
                    "pattern_label": pattern_label,
                    "traffic_pattern": traffic_pattern,
                    "op": op,
                    "flow_control": "off",
                    "fc": {},
                    "cc_scheme": "none",
                    "deficit_law": "drr",
                    "deficit_window": 32,
                    "deficit_bits": 6,
                    "deficit_delay": 3,
                    "deficit_min_rate": 0.25,
                    "deficit_side": "auto",
                    "cc_target": 0.20,
                    "cc_alpha": 0.25,
                    "cc_beta": 0.75,
                    "cc_additive": 0.05,
                    "dbid_depth": 8,
                    "dbid_read_depth": 2,
                    "dbid_min_depth": 1,
                    "dbid_max_depth": 32,
                    "dbid_policy": "fcfs",
                    "bottom_dat_cap": cap,
                    "etag_reserve_cycle": 10,
                    "itag_threshold": 100,
                    "bottom_reserved_slots": "off",
                    "bottom_reserved_slot_num": 1,
                    "sweep_stage": "collective_pareto",
                }
                item.update(overrides)
                jobs.append(item)

        def run_collective(item):
            child = run_dir / item["label"]
            child.mkdir(parents=True, exist_ok=False)
            config = child / "config"
            generate_config(
                config, item["flow_control"], args.top_3dio, item["fc"], item["op"],
                item["etag_reserve_cycle"], item["itag_threshold"],
                item["bottom_reserved_slots"], item["bottom_reserved_slot_num"])
            shutil.copy2(config / "assumptions.json", child / "assumptions.json")
            local = copy.copy(args)
            for key, value in item.items():
                if hasattr(local, key):
                    setattr(local, key, value)
            result = run_stage(exe, "C", config, child, args.cycles, env, timeouts["C"], local)
            write_payload(child, dict(item), [result])
            return item, child, result

        labeled = []
        all_ok = True
        with ThreadPoolExecutor(max_workers=min(args.batch_workers, len(jobs))) as pool:
            futures = [pool.submit(run_collective, item) for item in jobs]
            for future in futures:
                item, child, result = future.result()
                labeled.append((item["label"], child))
                summary = result.get("summary", {})
                traffic = summary.get("traffic", {})
                expected = traffic.get("expected_txns")
                valid = (result["returncode"] == 0 and not summary.get("abort_note") and
                         expected is not None and traffic.get("accepted") == expected and
                         traffic.get("done") == expected)
                print(f"{item['label']}: rc={result['returncode']} "
                      f"done={traffic.get('done')}/{expected}", flush=True)
                if not valid:
                    all_ok = False
        extra = ["--collective-pareto"]
        for label, child in labeled:
            extra += ["--run", f"{label}={child}"]
        payload = write_payload(run_dir, {
            "target": "ha", "top_dies": 6, "txns_per_pair": 2,
            "batch": [str(path) for _, path in labeled],
            "collective_pareto": [label for label, _ in labeled],
            "patterns": [item[0] for item in patterns],
        }, [])
        payload["report_rc"] = emit_report(run_dir, extra)
        (run_dir / "run.json").write_text(json.dumps(payload, indent=2) + "\n")
        print("Run directory: " + str(run_dir), flush=True)
        return 0 if all_ok and payload["report_rc"] == 0 else 1

    if args.batch_soc_sweep:
        srcfc = {"rate": 112, "credit": 2, "spread": 3, "window": 16, "timeout": 64}
        labeled = []
        all_ok = True

        def job(label, op, stage, **overrides):
            item = {
                "label": label, "op": op, "sweep_stage": stage,
                "flow_control": "off", "fc": {}, "cc_scheme": "none",
                "deficit_law": "drr", "deficit_window": 16, "deficit_bits": 6,
                "deficit_delay": 3, "deficit_min_rate": 0.25, "deficit_side": "auto",
                "dbid_depth": 8, "dbid_read_depth": 2, "dbid_policy": "fcfs",
                "bottom_dat_cap": 96, "etag_reserve_cycle": 10,
                "itag_threshold": 100, "bottom_reserved_slots": "off",
                "bottom_reserved_slot_num": 1,
            }
            item.update(overrides)
            return item

        def run_one(item):
            label = item["label"]
            child = run_dir / label
            child.mkdir(parents=True, exist_ok=False)
            config = child / "config"
            generate_config(
                config, item["flow_control"], args.top_3dio, item["fc"], item["op"],
                item["etag_reserve_cycle"], item["itag_threshold"],
                item["bottom_reserved_slots"], item["bottom_reserved_slot_num"])
            shutil.copy2(config / "assumptions.json", child / "assumptions.json")
            local = copy.copy(args)
            for key, value in item.items():
                if hasattr(local, key):
                    setattr(local, key, value)
            result = run_stage(exe, "C", config, child, args.cycles, env, timeouts["C"], local)
            extra = dict(item)
            extra.update({"target": "ha", "top_dies": 6, "txns_per_pair": 2})
            write_payload(child, extra, [result])
            return item, child, result

        def run_group(items):
            nonlocal all_ok
            if not items:
                return []
            print(f"Running sweep group {items[0]['sweep_stage']} ({len(items)} jobs)", flush=True)
            completed = []
            with ThreadPoolExecutor(max_workers=min(args.batch_workers, len(items))) as pool:
                futures = [pool.submit(run_one, item) for item in items]
                for future in futures:
                    item, child, result = future.result()
                    print(item["label"] + ": rc=" + str(result["returncode"]), flush=True)
                    completed.append((item, child, result))
                    labeled.append((item["label"], child))
                    summary = result.get("summary", {})
                    traffic = summary.get("traffic", {})
                    if (result["returncode"] != 0 or summary.get("abort_note") or
                            traffic.get("accepted") != 11520 or traffic.get("done") != 11520):
                        all_ok = False
            return completed

        def valid(entry):
            summary = entry[2].get("summary", {})
            traffic = summary.get("traffic", {})
            return (entry[2].get("returncode") == 0 and not summary.get("abort_note") and
                    traffic.get("accepted") == 11520 and traffic.get("done") == 11520)

        def best(entries):
            candidates = [entry for entry in entries if valid(entry)]
            if not candidates:
                raise RuntimeError("No valid sweep candidate in " +
                                   (entries[0][0]["sweep_stage"] if entries else "empty group"))
            return min(candidates, key=lambda entry: entry[2]["summary"]["g_soc_time"])

        # Stage 1: setup baselines and bottom DAT guard sensitivity.
        stage1 = run_group([
            job("s1_read_off_cap96", "read", "s1_cap", bottom_dat_cap=96),
            job("s1_read_off_cap192", "read", "s1_cap", bottom_dat_cap=192),
            job("s1_read_off_cap384", "read", "s1_cap", bottom_dat_cap=384),
            job("s1_write_off_cap96", "write", "s1_cap", bottom_dat_cap=96),
        ])
        read_caps = {entry[0]["bottom_dat_cap"]: entry for entry in stage1 if entry[0]["op"] == "read"}
        cap96 = read_caps[96][2]["summary"]["g_soc_time"]
        cap192 = read_caps[192][2]["summary"]["g_soc_time"]
        read_cap_sensitive = cap192 < 0.9 * cap96
        read_cap = best([read_caps[192], read_caps[384]])[0]["bottom_dat_cap"] if read_cap_sensitive else 96

        # Stage 2a: independent read/write admission depths.
        dbid_depth = []
        for depth in (2, 4, 8, 16, 32):
            dbid_depth.append(job(
                f"s2a_write_dbid_d{depth}_fcfs", "write", "s2a_dbid_depth",
                cc_scheme="dbid", dbid_depth=depth))
        for depth in (1, 2, 4, 8, 16):
            dbid_depth.append(job(
                f"s2a_read_dbid_rd{depth}_fcfs", "read", "s2a_dbid_depth",
                cc_scheme="dbid", dbid_read_depth=depth, bottom_dat_cap=read_cap))
        stage2a = run_group(dbid_depth)
        top_depth = {}
        for op in ("read", "write"):
            rows = [entry for entry in stage2a if entry[0]["op"] == op and valid(entry)]
            top_depth[op] = sorted(rows, key=lambda e: e[2]["summary"]["g_soc_time"])[:2]

        # Stage 2b: policy sweep at the two best depths.
        dbid_policy = []
        for op in ("read", "write"):
            for base in top_depth[op]:
                depth_key = "dbid_read_depth" if op == "read" else "dbid_depth"
                depth = base[0][depth_key]
                for policy in ("rr", "maxdef", "far"):
                    dbid_policy.append(job(
                        f"s2b_{op}_dbid_{depth_key}{depth}_{policy}", op, "s2b_dbid_policy",
                        cc_scheme="dbid", dbid_policy=policy, bottom_dat_cap=read_cap if op == "read" else 96,
                        **{depth_key: depth}))
        stage2b = run_group(dbid_policy)
        dbid_best = {
            op: best([entry for entry in stage2a + stage2b if entry[0]["op"] == op])
            for op in ("read", "write")
        }

        # Stage 2c: apply the other operation's best tuple as a cross-check.
        cross = []
        for op, other in (("read", "write"), ("write", "read")):
            source = dbid_best[other][0]
            cross.append(job(
                f"s2c_{op}_dbid_cross_from_{other}", op, "s2c_dbid_cross",
                cc_scheme="dbid", dbid_depth=source["dbid_depth"],
                dbid_read_depth=source["dbid_read_depth"], dbid_policy=source["dbid_policy"],
                bottom_dat_cap=read_cap if op == "read" else 96))
        run_group(cross)

        # Stage 3a: law x window.
        def_grid = []
        for op in ("read", "write"):
            for law in ("drr", "prop", "fixed"):
                for window in (16, 64, 256):
                    def_grid.append(job(
                        f"s3a_{op}_def_{law}_w{window}", op, "s3a_def_law_window",
                        flow_control="dat", fc=srcfc, cc_scheme="deficit",
                        deficit_law=law, deficit_window=window,
                        bottom_dat_cap=read_cap if op == "read" else 96))
        stage3a = run_group(def_grid)
        def_best = {
            op: best([entry for entry in stage3a if entry[0]["op"] == op])
            for op in ("read", "write")
        }

        # Stage 3b: one-at-a-time delay and broadcast-width coordinates.
        tune = []
        for op in ("read", "write"):
            base = def_best[op][0]
            for delay in (0, 21):
                tune.append({**base, "label": f"s3b_{op}_def_delay{delay}",
                             "sweep_stage": "s3b_def_delay_bits", "deficit_delay": delay})
            for bits in (3, 10):
                tune.append({**base, "label": f"s3b_{op}_def_bits{bits}",
                             "sweep_stage": "s3b_def_delay_bits", "deficit_bits": bits})
        stage3b = run_group(tune)
        for op in ("read", "write"):
            def_best[op] = best([def_best[op]] + [e for e in stage3b if e[0]["op"] == op])

        # Stage 3c: place the control domain on either endpoint side.
        side_jobs = []
        for op in ("read", "write"):
            base = def_best[op][0]
            for side in ("aic", "ha"):
                fields = {**base, "label": f"s3c_{op}_def_side_{side}",
                          "sweep_stage": "s3c_def_side", "deficit_side": side}
                side_jobs.append(fields)
        stage3c = run_group(side_jobs)
        for op in ("read", "write"):
            def_best[op] = best([def_best[op]] + [e for e in stage3c if e[0]["op"] == op])

        # Stage 3d: only meaningful when proportional control won.
        rate_jobs = []
        for op in ("read", "write"):
            base = def_best[op][0]
            if base["deficit_law"] == "prop":
                for rate in (0.5, 0.75):
                    fields = {**base, "label": f"s3d_{op}_def_minrate{rate}",
                              "sweep_stage": "s3d_def_minrate", "deficit_min_rate": rate}
                    rate_jobs.append(fields)
        stage3d = run_group(rate_jobs)
        for op in ("read", "write"):
            rows = [def_best[op]] + [e for e in stage3d if e[0]["op"] == op]
            def_best[op] = best(rows)

        # Stage 4: tag knobs on FC-off and on the best DBID/deficit control base.
        control_best = {
            op: best([dbid_best[op], def_best[op]])
            for op in ("read", "write")
        }
        tag_jobs = []
        for op in ("read", "write"):
            off_base = job("unused", op, "unused", bottom_dat_cap=read_cap if op == "read" else 96)
            for base_name, base in (("off", off_base), ("bestcc", control_best[op][0])):
                for threshold in (4, 8, 16, 32, 100):
                    fields = {**base, "label": f"s4a_{op}_{base_name}_itag{threshold}",
                              "sweep_stage": "s4a_itag", "itag_threshold": threshold}
                    tag_jobs.append(fields)
                for reserve in (2, 4, 10, 20):
                    fields = {**base, "label": f"s4b_{op}_{base_name}_etag{reserve}",
                              "sweep_stage": "s4b_etag", "etag_reserve_cycle": reserve}
                    tag_jobs.append(fields)
                for slots in ("rbrg", "dio", "both"):
                    for count in (1, 2):
                        fields = {**base, "label": f"s4c_{op}_{base_name}_{slots}_n{count}",
                                  "sweep_stage": "s4c_reserved_slots",
                                  "bottom_reserved_slots": slots,
                                  "bottom_reserved_slot_num": count}
                        tag_jobs.append(fields)
        run_group(tag_jobs)

        extra = ["--sweep"]
        for label, child in labeled:
            extra += ["--run", f"{label}={child}"]
        payload = write_payload(run_dir, {
            "target": "ha", "top_dies": 6, "txns_per_pair": 2,
            "batch": [str(path) for _, path in labeled],
            "soc_sweep": [label for label, _ in labeled],
            "read_cap_sensitive": read_cap_sensitive,
            "selected_read_bottom_dat_cap": read_cap,
        }, [])
        payload["report_rc"] = emit_report(run_dir, extra)
        (run_dir / "run.json").write_text(json.dumps(payload, indent=2) + "\n")
        print("Run directory: " + str(run_dir), flush=True)
        return 0 if all_ok and payload["report_rc"] == 0 else 1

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
    generate_config(config, args.flow_control, args.top_3dio, single_fc, args.op,
                    ctrl=vars(args))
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
