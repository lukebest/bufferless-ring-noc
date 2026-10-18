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


def optimization_flags(opt: str, march_native: bool, lto: bool):
    """Return the codegen flags for one soc_sim build.

    o1 keeps the historical debug build. o2/o3 drop the frame-pointer constraint.
    -ffp-contract=off is mandatory with -march=native: clang would otherwise fold
    the clock accumulators into FMA and move clock edges by a cycle.
    """
    if opt == "o1":
        flags = ["-O1", "-g", "-fno-omit-frame-pointer"]
    elif opt == "o2":
        flags = ["-O2", "-g", "-ffp-contract=off"]
    elif opt == "o3":
        flags = ["-O3", "-g", "-ffp-contract=off"]
    else:
        raise RuntimeError("unknown --opt " + opt)
    if march_native:
        if "-ffp-contract=off" not in flags:
            flags.append("-ffp-contract=off")
        flags.append("-march=native")
    if lto:
        flags.append("-flto")
    return flags


def build(sanitize: bool, jobs: int, opt: str = "o3", march_native: bool = False, lto: bool = False):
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
        "-std=c++17", *optimization_flags(opt, march_native, lto), "-ferror-limit=12",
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


# Set from --bottom-latency-source / --top-source / --bottom-flit-bytes in main(); generate_config falls
# back to them so the batch drivers (collapse_batch.py) inherit the command-line choice.
DEFAULTS = {"bottom_latency_source": "real", "top_source": "real", "bottom_flit_bytes": 128}


def generate_config(output: Path, flow: str, profile="hardware", itag_policy="fixed",
                    itag_max_tags=1, itag_age_boost=4, itag_window=64,
                    etag_fc=False, etag_max_slots=1, itag_uarch=False, etag_uarch=False,
                    itag_scope="all", etag_scope="all", bottom_latency_source=None,
                    bottom_flit_bytes=None, top_source=None):
    if flow not in ("off", "on"):
        raise RuntimeError("flow control must be off or on")
    command = [sys.executable, str(HERE / "gen_config.py"),
               "--output", str(output), "--flow-control", flow,
               "--fc-profile", profile,
               "--itag-policy", itag_policy,
               "--itag-max-tags", str(itag_max_tags),
               "--itag-age-boost", str(itag_age_boost),
               "--itag-window", str(itag_window),
               "--itag-scope", itag_scope,
               "--etag-scope", etag_scope,
               "--etag-max-slots", str(etag_max_slots),
               "--bottom-latency-source", bottom_latency_source or DEFAULTS["bottom_latency_source"],
               "--top-source", top_source or DEFAULTS["top_source"],
               "--bottom-flit-bytes", str(bottom_flit_bytes or DEFAULTS["bottom_flit_bytes"])]
    if etag_fc:
        command.append("--etag-fc")
    if itag_uarch:
        command.append("--itag-uarch")
    if etag_uarch:
        command.append("--etag-uarch")
    if subprocess.call(command):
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


def run_stage(exe, stage, config, run_dir, cycles, env, timeout, args):
    stage_dir = run_dir / stage
    stage_dir.mkdir(parents=True, exist_ok=True)
    command = [str(exe), "--mode", stage, "--config", str(config),
               "--output", str(stage_dir), "--cycles", str(cycles),
               "--outstanding", str(args.outstanding),
               "--op", args.op,
               "--traffic-pattern", args.traffic_pattern,
               "--collective-root", str(args.collective_root),
               "--collective-chunks", str(getattr(args, "collective_chunks", 1)),
               "--txns-per-pair", str(args.txns_per_pair),
               "--bytes-per-txn", str(args.bytes_per_txn),
               "--bottom-flit-bytes", str(getattr(args, "bottom_flit_bytes", DEFAULTS["bottom_flit_bytes"])),
               "--sample-every", str(args.sample_every),
               "--top-dies", str(args.top_dies),
               "--flow-control", args.flow_control]
    if args.open_loop:
        command.append("--open-loop")
    if getattr(args, "sub_rr", False):
        command.append("--sub-rr")
    if getattr(args, "order_seed", 0):
        command += ["--order-seed", str(args.order_seed)]
    if getattr(args, "dst_win_read", 0):
        command += ["--dst-win-read", str(args.dst_win_read)]
    if getattr(args, "dst_win_write", 0):
        command += ["--dst-win-write", str(args.dst_win_write)]
    if getattr(args, "dst_win_port", 0):
        command += ["--dst-win-port", str(args.dst_win_port)]
    if getattr(args, "dst_win_lookahead", 0):
        command += ["--dst-win-lookahead", str(args.dst_win_lookahead)]
    if getattr(args, "start_jitter_seed", 0):
        command += ["--start-jitter-seed", str(args.start_jitter_seed)]
    if getattr(args, "dly_target_read", 0):
        command += ["--dly-target-read", str(args.dly_target_read)]
    if getattr(args, "dly_target_write", 0):
        command += ["--dly-target-write", str(args.dly_target_write)]
    if getattr(args, "dly_target_read", 0) or getattr(args, "dly_target_write", 0):
        command += ["--dly-init", str(getattr(args, "dly_init", 16)),
                    "--dly-min", str(getattr(args, "dly_min", 2)),
                    "--dly-add", str(getattr(args, "dly_add", 1))]
    if getattr(args, "alw_sig", "off") != "off":
        command += ["--alw-sig", args.alw_sig,
                    "--alw-wmin", str(getattr(args, "alw_wmin", 4)),
                    "--alw-wmax", str(getattr(args, "alw_wmax", 512)),
                    "--alw-winit", str(getattr(args, "alw_winit", 0)),
                    "--alw-bp-k", str(getattr(args, "alw_bp_k", 1)),
                    "--alw-md-shift", str(getattr(args, "alw_md_shift", 1)),
                    "--alw-ai", str(getattr(args, "alw_ai", 1)),
                    "--alw-ai-shift", str(getattr(args, "alw_ai_shift", 0)),
                    "--alw-cut-gap", str(getattr(args, "alw_cut_gap", 500)),
                    "--alw-rtt-ns", str(getattr(args, "alw_rtt_ns", 200)),
                    "--alw-rtt0-ns", str(getattr(args, "alw_rtt0_ns", 100)),
                    "--alw-share", str(getattr(args, "alw_share", 0)),
                    "--alw-share-frac", str(getattr(args, "alw_share_frac", 0.5)),
                    "--alw-mux-mode", getattr(args, "alw_mux_mode", "occ"),
                    "--alw-mux-k", str(getattr(args, "alw_mux_k", 32)),
                    "--alw-multi", str(getattr(args, "alw_multi", 0)),
                    "--alw-multi-epoch", str(getattr(args, "alw_multi_epoch", 100))]
    if getattr(args, "lw_mode", "off") != "off":
        command += ["--lw-mode", args.lw_mode]
        for key in ("hi", "lo", "thi", "tlo", "cap", "wmin", "winit", "pool", "base"):
            command += ["--lw-" + key, str(getattr(args, "lw_" + key))]
    for key in ("active_dies", "active_cores", "probe_link", "probe_txns"):
        if getattr(args, key, 0):
            command += ["--" + key.replace("_", "-"), str(getattr(args, key))]
    for key in ("target_link", "probe_core"):
        if getattr(args, key, -1) >= 0:
            command += ["--" + key.replace("_", "-"), str(getattr(args, key))]
    command += ["--inject-prob", str(args.inject_prob),
                "--inject-seed", str(args.inject_seed),
                "--hotspot-frac", str(getattr(args, "hotspot_frac", 0)),
                "--hotspot-partition", str(getattr(args, "hotspot_partition", 0)),
                "--cc-scheme", getattr(args, "cc_scheme", "none"),
                "--deficit-law", getattr(args, "deficit_law", "drr"),
                "--deficit-side", getattr(args, "deficit_side", "auto"),
                "--deficit-window", str(getattr(args, "deficit_window", 64)),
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
                "--dbid-policy", getattr(args, "dbid_policy", "fcfs")]
    if str(getattr(args, "cc_scheme", "none")).startswith("ca_"):
        command += ["--ca-rtt", str(getattr(args, "ca_rtt", 50.0)),
                    "--ca-period", str(getattr(args, "ca_period", 12.8)),
                    "--ca-rate-period", str(getattr(args, "ca_rate_period", 51.2)),
                    "--ca-headroom", str(getattr(args, "ca_headroom", 1.0)),
                    "--ca-iters", str(getattr(args, "ca_iters", 1)),
                    "--ca-grain", str(getattr(args, "ca_grain", "core")),
                    "--ca-look", str(getattr(args, "ca_look", 4)),
                    "--ca-link-credit", str(getattr(args, "ca_link_credit", 96)),
                    "--ca-ha-credit", str(getattr(args, "ca_ha_credit", 64)),
                    "--ca-core-grants", str(getattr(args, "ca_core_grants", 2)),
                    "--ca-qdepth", str(getattr(args, "ca_qdepth", 64)),
                    "--ca-burst", str(getattr(args, "ca_burst", 4))]
    if getattr(args, "hotspot_ha_count", 6) != 6:
        command += ["--hotspot-ha-count", str(args.hotspot_ha_count)]
    if getattr(args, "strict_validate", False):
        command.append("--strict-validate")
    command += ["--die-threads", str(getattr(args, "die_threads", 1))]
    log = stage_dir / "soc_sim.log"
    progress = stage_dir / "out" / "heartbeat.txt"
    code = bounded(command, REPO, log, timeout=timeout, env=env,
                   progress_path=progress, stall_timeout=args.timeout)
    summary = {}
    summary_path = stage_dir / "summary.json"
    if summary_path.exists():
        summary = json.loads(summary_path.read_text())
    return {"stage": stage, "returncode": code, "summary": summary, "log": str(log)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--stages", nargs="+", choices=("A", "B", "C"), default=["A", "B", "C"])
    parser.add_argument("--output", type=Path)
    parser.add_argument("--jobs", type=int, default=8)
    parser.add_argument("--opt", choices=("o1", "o2", "o3"), default="o3",
                        help="o1 is the historical -O1 -fno-omit-frame-pointer build")
    parser.add_argument("--march-native", action="store_true",
                        help="add -march=native; -ffp-contract=off is forced on with it")
    parser.add_argument("--lto", action="store_true", help="link-time optimization (-flto)")
    parser.add_argument("--sanitize", action="store_true")
    parser.add_argument("--no-sanitize", action="store_true")
    parser.add_argument("--flow-control", choices=("off", "on"), default="off")
    parser.add_argument("--fc-profile", choices=("hardware", "experiment_srcfc"), default="hardware")
    parser.add_argument("--itag-policy", choices=("fixed", "age", "deficit"), default="fixed")
    parser.add_argument("--itag-max-tags", type=int, default=1)
    parser.add_argument("--itag-age-boost", type=int, default=4)
    parser.add_argument("--itag-window", type=int, default=64)
    parser.add_argument("--etag-fc", action="store_true")
    parser.add_argument("--etag-max-slots", type=int, default=1)
    parser.add_argument("--op", choices=("read", "write"), default="read")
    parser.add_argument("--traffic-pattern",
                        choices=("uniform", "broadcast", "gather", "reduce",
                                 "allgather", "allreduce", "alltoall"),
                        default="uniform")
    parser.add_argument("--collective-root", type=int, default=0)
    parser.add_argument("--collective-chunks", type=int, default=1,
                        help="repeat each collective cell this many chunks")
    parser.add_argument("--txns-per-pair", type=int, default=4)
    parser.add_argument("--bytes-per-txn", type=int, default=512)
    parser.add_argument("--bottom-flit-bytes", type=int, default=128,
                        help="bottom-die DAT flit bytes (noc_setup.md:307: 128). The top die stays 64 B and the "
                             "3DIO Mux re-flitizes. 64 reproduces the pre-2026-10-14 model")
    parser.add_argument("--bottom-latency-source", choices=("real", "inferred"), default="real",
                        help="bottom ring link tables: real = docs/Network_parameterN.csv(+_Req/_Snp); "
                             "inferred = the legacy flat tables of gen_config.py")
    parser.add_argument("--top-source", choices=("real", "inferred"), default="real",
                        help="top ring_cfg: real = docs/top_ring_cfg/ring_cfg; inferred = the legacy gen_config.py "
                             "tables (flat link latency 2, COC inLatency 1), which reproduces the pre-2026-10-14 top die")
    parser.add_argument("--sample-every", type=int, default=500)
    parser.add_argument("--top-dies", type=int, default=12)
    parser.add_argument("--open-loop", action="store_true")
    parser.add_argument("--sub-rr", action="store_true",
                        help="round-robin CHI Rsp/Dat across subchannels")
    parser.add_argument("--dst-win-read", type=int, default=0,
                        help="per-(core, 3DIO link) outstanding read window; 0 = unlimited")
    parser.add_argument("--dst-win-write", type=int, default=0,
                        help="per-(core, 3DIO link) outstanding write window; 0 = unlimited")
    parser.add_argument("--dst-win-port", type=int, default=0,
                        help="dstwin: 1 = per-port head-of-line blocking instead of per-core; 0 = off")
    parser.add_argument("--dst-win-lookahead", type=int, default=0,
                        help="dstwin: a window-blocked head may be bypassed by the first of the next L "
                             "entries whose link has room; 0/1 = strictly in order")
    parser.add_argument("--start-jitter-seed", type=int, default=0,
                        help="per-core start delay in [0,15] cycles from this seed; 0 = off")
    parser.add_argument("--dly-target-read", type=int, default=0,
                        help="dlywin: read RTT target in ns for the adaptive per-core window; 0 = off")
    parser.add_argument("--dly-target-write", type=int, default=0,
                        help="dlywin: write RTT target in ns for the adaptive per-core window; 0 = off")
    parser.add_argument("--dly-init", type=int, default=16, help="dlywin initial window")
    parser.add_argument("--dly-min", type=int, default=2, help="dlywin minimum window")
    parser.add_argument("--dly-add", type=int, default=1, help="dlywin minimum additive step")
    parser.add_argument("--alw-sig", choices=("off", "rtt", "mux"), default="off",
                        help="alw: adaptive per-(core, 3DIO link) read window, congestion signal; off = disabled")
    parser.add_argument("--alw-wmin", type=int, default=4, help="alw minimum window")
    parser.add_argument("--alw-wmax", type=int, default=512, help="alw maximum / initial window")
    parser.add_argument("--alw-winit", type=int, default=0, help="alw initial window; 0 = alw-wmax (fully open)")
    parser.add_argument("--alw-bp-k", type=int, default=1,
                        help="alw mux bp: mark if >= K flits still wait in the bottom-side DAT queue (rx depth 5)")
    parser.add_argument("--alw-md-shift", type=int, default=1, help="alw cut: W -= W >> shift")
    parser.add_argument("--alw-ai", type=int, default=1, help="alw additive increase per clean sample")
    parser.add_argument("--alw-ai-shift", type=int, default=0,
                        help="alw: >0 makes the clean step max(ai, W >> shift) (faster recovery on sparse samples)")
    parser.add_argument("--alw-cut-gap", type=int, default=500,
                        help="alw min sim cycles (0.2 ns) between cuts on one link; 500 = 100 ns")
    parser.add_argument("--alw-rtt-ns", type=int, default=200, help="alw rtt: probe RTT threshold, ns")
    parser.add_argument("--alw-rtt0-ns", type=int, default=100, help="alw rtt+share: unloaded RTT, ns")
    parser.add_argument("--alw-share", type=int, default=0,
                        help="alw rtt: 1 = cut only if own in-flight on the link < share-frac * estimated queue")
    parser.add_argument("--alw-share-frac", type=float, default=0.5)
    parser.add_argument("--alw-mux-mode", choices=("occ", "bp", "either"), default="occ",
                        help="alw mux: mark on DAT FIFO occupancy >= K, bottom-side backpressure, or either")
    parser.add_argument("--alw-mux-k", type=int, default=32, help="alw mux occ threshold (FIFO depth 40)")
    parser.add_argument("--alw-multi", type=int, default=0,
                        help="alw mux: 1 = mark only while >= 2 distinct cores read through the link")
    parser.add_argument("--alw-multi-epoch", type=int, default=100, help="alw multi epoch, ns")
    parser.add_argument("--lw-mode", choices=("off", "gate", "share", "pool"), default="off",
                        help="lw: adaptive dstwin on the per-link read in-flight counted at the top-side 3DIO")
    parser.add_argument("--lw-hi", type=int, default=32, help="lw gate: window while the link is clean")
    parser.add_argument("--lw-lo", type=int, default=12, help="lw gate: window after a congestion bit")
    parser.add_argument("--lw-thi", type=int, default=64, help="lw gate: set the bit at >= this many reads in flight")
    parser.add_argument("--lw-tlo", type=int, default=40, help="lw gate: clear the bit at <= this many")
    parser.add_argument("--lw-cap", type=int, default=48, help="lw share: per-link budget split over active cores")
    parser.add_argument("--lw-wmin", type=int, default=12, help="lw share: window floor")
    parser.add_argument("--lw-winit", type=int, default=12, help="lw share: initial window")
    parser.add_argument("--lw-pool", type=int, default=48, help="lw pool: shared credits per link")
    parser.add_argument("--lw-base", type=int, default=0, help="lw pool: per-(core, link) local floor")
    parser.add_argument("--active-dies", type=int, default=0, help="scene: first N top dies issue; 0 = all")
    parser.add_argument("--active-cores", type=int, default=0, help="scene: first N cores per active die; 0 = all")
    parser.add_argument("--target-link", type=int, default=-1, help="scene: active cores read one 3DIO link")
    parser.add_argument("--probe-core", type=int, default=-1, help="scene: core rank reading only --probe-link")
    parser.add_argument("--probe-link", type=int, default=0)
    parser.add_argument("--probe-txns", type=int, default=0, help="scene: probe core quota; 0 = HAs x txns-per-pair")
    parser.add_argument("--batch-lw", action="store_true",
                        help="adaptive dstwin (lw) screen: configs x scenes E1-E3 (env SOC_LW_CONFIGS/SCENES/SEEDS)")
    parser.add_argument("--inject-prob", type=float, default=1.0)
    parser.add_argument("--inject-seed", type=int, default=1)
    parser.add_argument("--order-seed", type=int, default=0,
                        help="perturb each core's HA walk start cursors (uniform traffic); 0 = default order")
    parser.add_argument("--outstanding", type=int, default=0,
                        help="0 uses hardware_setup: read 512, write 256")
    parser.add_argument("--cycles", type=int, default=200000)
    parser.add_argument("--timeout", type=int, default=7200)
    parser.add_argument("--build-only", action="store_true")
    parser.add_argument("--hotspot-frac", type=float, default=0.0)
    parser.add_argument("--hotspot-partition", type=int, default=0)
    parser.add_argument("--hotspot-ha-count", type=int, default=6,
                        help="test knob: restrict the hotspot to the first N (1..6) HAs of the partition")
    parser.add_argument("--cc-scheme", default="none")
    parser.add_argument("--deficit-law", default="drr")
    parser.add_argument("--deficit-side", default="auto")
    parser.add_argument("--deficit-window", type=int, default=64)
    parser.add_argument("--deficit-bits", type=int, default=6)
    parser.add_argument("--deficit-delay", type=int, default=3)
    parser.add_argument("--deficit-min-rate", type=float, default=0.25)
    parser.add_argument("--cc-target", type=float, default=0.20)
    parser.add_argument("--cc-alpha", type=float, default=0.25)
    parser.add_argument("--cc-beta", type=float, default=0.75)
    parser.add_argument("--cc-additive", type=float, default=0.05)
    parser.add_argument("--dbid-depth", type=int, default=8)
    parser.add_argument("--dbid-read-depth", type=int, default=2)
    parser.add_argument("--dbid-min-depth", type=int, default=1)
    parser.add_argument("--dbid-max-depth", type=int, default=32)
    parser.add_argument("--dbid-policy", default="fcfs")
    parser.add_argument("--ca-rtt", type=float, default=50.0, help="central arbiter control RTT, ns")
    parser.add_argument("--ca-period", type=float, default=12.8, help="arbitration epoch, ns")
    parser.add_argument("--ca-rate-period", type=float, default=51.2, help="ca_rate recompute period, ns")
    parser.add_argument("--ca-headroom", type=float, default=1.0)
    parser.add_argument("--ca-iters", type=int, default=1, help="ca_gislip iterations before the fill pass")
    parser.add_argument("--ca-grain", choices=("core", "group"), default="core")
    parser.add_argument("--ca-look", type=int, default=4, help="ca_credit FIFO lookahead")
    parser.add_argument("--ca-link-credit", type=int, default=96, help="in-flight txns per 3DIO link")
    parser.add_argument("--ca-ha-credit", type=int, default=64, help="in-flight txns per HA")
    parser.add_argument("--ca-core-grants", type=int, default=2, help="grants per core per epoch")
    parser.add_argument("--ca-qdepth", type=int, default=64, help="source queue depth per core")
    parser.add_argument("--ca-burst", type=int, default=4, help="token bucket depth, txns")
    parser.add_argument("--batch-central", action="store_true",
                        help="central arbitration sweep (see central_batch.py)")
    parser.add_argument("--central-set", default="main", help="central_batch job set: main, pareto, rtt, smoke, all")
    parser.add_argument("--strict-validate", action="store_true",
                        help="run CHIPort::validate_all on every cycle; default is every 4096 plus the last")
    parser.add_argument("--die-threads", type=int, default=1,
                        help="threads for per-die endpoint/ring phases; keep 1 when using --batch-workers")
    parser.add_argument("--batch-load-curve", action="store_true")
    parser.add_argument("--batch-collapse-calib", action="store_true")
    parser.add_argument("--batch-pareto4", action="store_true")
    parser.add_argument("--batch-collective", action="store_true")
    parser.add_argument("--batch-collective-collapse", action="store_true")
    parser.add_argument("--batch-uarch", action="store_true")
    parser.add_argument("--batch-itag-scope", action="store_true",
                        help="i-tag policies enabled on top dies only or bottom dies only")
    parser.add_argument("--batch-subrr", action="store_true",
                        help="subchannel round-robin load curve and makespan")
    parser.add_argument("--batch-dstwin", action="store_true",
                        help="per-(core, 3DIO link) outstanding window makespan sweep")
    parser.add_argument("--batch-robust", action="store_true",
                        help="makespan robustness: several order/inject-seed samples per configuration")
    parser.add_argument("--batch-coll-dstwin", action="store_true",
                        help="collective scenes x {off,srcfc,dstwin} configs x start-jitter seeds")
    parser.add_argument("--batch-alw-screen", action="store_true",
                        help="alw screening: configs x scenes (env SOC_ALW_CONFIGS/SCENES/SEEDS)")
    parser.add_argument("--batch-dlywin", action="store_true",
                        help="delay-based adaptive per-core window makespan sweep")
    parser.add_argument("--batch-etag-scope", action="store_true",
                        help="e-tag flow control on top dies only or bottom dies only")
    parser.add_argument("--top3", type=Path, default=None)
    parser.add_argument("--batch-workers", type=int, default=10,
                        help="parallel batch jobs; default 10 from a measured ~0.8 GiB RSS "
                             "on this 12-core, 15 GiB machine (14 would swap)")
    args = parser.parse_args()
    if args.jobs < 1 or args.jobs > 16:
        parser.error("--jobs must be 1..16")
    if args.top_dies < 1 or args.top_dies > 12:
        parser.error("--top-dies must be 1..12")
    if args.bottom_flit_bytes < 64 or args.bottom_flit_bytes % 64:
        parser.error("--bottom-flit-bytes must be a multiple of 64")
    DEFAULTS["bottom_latency_source"] = args.bottom_latency_source
    DEFAULTS["top_source"] = args.top_source
    DEFAULTS["bottom_flit_bytes"] = args.bottom_flit_bytes
    exe, build_dir, record = build(args.sanitize, args.jobs, args.opt, args.march_native, args.lto)
    if args.build_only:
        print("Build ready: " + str(exe))
        return 0
    now = datetime.datetime.now(datetime.timezone.utc)
    run_dir = (args.output or OUT_ROOT / now.strftime("%Y%m%dT%H%M%S%fZ")).resolve()
    resume = run_dir.exists() and (
        args.batch_load_curve or args.batch_collapse_calib or args.batch_pareto4
        or args.batch_collective or args.batch_collective_collapse or args.batch_uarch
        or args.batch_itag_scope or args.batch_subrr or args.batch_etag_scope
        or args.batch_dstwin or args.batch_dlywin or args.batch_robust or args.batch_coll_dstwin
        or args.batch_alw_screen or args.batch_central or args.batch_lw)
    run_dir.mkdir(parents=True, exist_ok=resume)
    env = sanitizer_env() if args.sanitize else dict(os.environ)
    timeouts = {"A": min(900, args.timeout), "B": args.timeout, "C": args.timeout}

    def write_payload(path, extra, results):
        payload = {
            "command": sys.argv,
            "compiler": record["compiler_version"],
            "sanitize": args.sanitize,
            "flow_control": extra.get("flow_control", args.flow_control),
            "op": extra.get("op", args.op),
            "traffic_pattern": extra.get("traffic_pattern", args.traffic_pattern),
            "collective_root": args.collective_root,
            "txns_per_pair": extra.get("txns_per_pair", args.txns_per_pair),
            "bytes_per_txn": extra.get("bytes_per_txn", args.bytes_per_txn),
            "bottom_flit_bytes": args.bottom_flit_bytes,
            "bottom_latency_source": args.bottom_latency_source,
            "top_source": args.top_source,
            "outstanding": extra.get("outstanding", args.outstanding),
            "top_dies": args.top_dies,
            "open_loop": extra.get("open_loop", args.open_loop),
            "sub_rr": extra.get("sub_rr", args.sub_rr),
            "order_seed": extra.get("order_seed", args.order_seed),
            "inject_seed": extra.get("inject_seed", args.inject_seed),
            "dst_win_read": extra.get("dst_win_read", args.dst_win_read),
            "dst_win_write": extra.get("dst_win_write", args.dst_win_write),
            "dst_win_port": extra.get("dst_win_port", args.dst_win_port),
            "dst_win_lookahead": extra.get("dst_win_lookahead", args.dst_win_lookahead),
            "start_jitter_seed": extra.get("start_jitter_seed", args.start_jitter_seed),
            "dly_target_read": extra.get("dly_target_read", args.dly_target_read),
            "dly_target_write": extra.get("dly_target_write", args.dly_target_write),
            "alw_sig": extra.get("alw_sig", args.alw_sig),
            "inject_prob": extra.get("inject_prob", args.inject_prob),
            "sample_every": args.sample_every,
            "build": str(build_dir),
            "results": results,
            "src_patch": "",
            "return_path": "HA chi_send DAT/RSP through bottom NoC to 3DIO",
        }
        payload.update(extra)
        (path / "run.json").write_text(json.dumps(payload, indent=2) + "\n")
        return payload

    def emit_report(path, extra_args=None):
        report_py = ARTIFACTS / "venv" / "bin" / "python"
        reporter = str(report_py) if report_py.exists() else sys.executable
        cmd = [reporter, str(HERE / "makespan_report.py"), str(path),
               "--output", str(path / "report.html")]
        if extra_args:
            cmd.extend(extra_args)
        return subprocess.call(cmd)

    if args.batch_uarch and args.top3 is None:
        args.top3 = REPO / "out/noc_collective11/top3.json"
    if args.batch_central:
        from central_batch import run_mode as run_central
        return run_central(args, exe, env, timeouts, run_dir, generate_config, run_stage,
                           write_payload, emit_report)
    if (args.batch_load_curve or args.batch_collapse_calib or args.batch_pareto4
            or args.batch_collective or args.batch_collective_collapse or args.batch_uarch
            or args.batch_itag_scope or args.batch_subrr or args.batch_etag_scope
            or args.batch_dstwin or args.batch_dlywin or args.batch_robust or args.batch_coll_dstwin
        or args.batch_alw_screen or args.batch_lw):
        from collapse_batch import run_mode
        return run_mode(args, exe, env, timeouts, run_dir, generate_config, run_stage,
                        write_payload, emit_report)

    config = run_dir / "config"
    generate_config(config, args.flow_control,
                    profile=args.fc_profile,
                    itag_policy=args.itag_policy,
                    itag_max_tags=args.itag_max_tags,
                    itag_age_boost=args.itag_age_boost,
                    itag_window=args.itag_window,
                    etag_fc=args.etag_fc,
                    etag_max_slots=args.etag_max_slots)
    shutil.copy2(config / "assumptions.json", run_dir / "assumptions.json")
    results = []
    for stage in args.stages:
        print("Running stage " + stage, flush=True)
        started = time.monotonic()
        result = run_stage(exe, stage, config, run_dir, args.cycles, env, timeouts[stage], args)
        elapsed = time.monotonic() - started
        results.append(result)
        ticks = (result.get("summary") or {}).get("ticks") or 0
        rate = (ticks / elapsed) if elapsed else 0.0
        print(f"{stage}: rc={result['returncode']} {rate:.1f} cycles/s ({elapsed:.1f}s)", flush=True)
        if result["returncode"] not in (0,) and stage != "C":
            print("Stopping before later stages after " + stage, flush=True)
            break
    payload = write_payload(run_dir, {}, results)
    payload["report_rc"] = emit_report(run_dir)
    (run_dir / "run.json").write_text(json.dumps(payload, indent=2) + "\n")
    print("Run directory: " + str(run_dir), flush=True)
    return 0 if all(item["returncode"] == 0 for item in results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
