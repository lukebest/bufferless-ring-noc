#!/usr/bin/env python3
"""Build and run the 2x2 reticle harness on src/ ChiRingFabric.

Same compiler flags, include order and dependency checks as
tests/3ddram_soc_sim/run_3ddram.py; only the harness sources differ.
"""
import argparse
import hashlib
import json
import shutil
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
WRAPPER = REPO / "tests/esl_wrapper"
ARTIFACTS = REPO / "artifacts/reticle4_sim"
sys.path.insert(0, str(WRAPPER))
sys.path.insert(0, str(REPO / "tests/3ddram_soc_sim"))
from prepare_boost import prepare  # noqa: E402
import run_3ddram  # noqa: E402
import gen_config_r4  # noqa: E402

HARNESS = ["reticle.cpp", "r4soc.cpp", "r4global.cpp", "r4_main.cpp", "rg.cpp", "executor.cpp"]
HEADERS = ["reticle.h", "r4soc.h", "r4global.h", "d2d.h", "rg.h", "executor.h"]


def build(jobs: int, check_hash: bool = True):
    originals = run_3ddram.verify_originals() if check_hash else run_3ddram.expected_sources()
    lock = json.loads((WRAPPER / "dependencies.json").read_text())
    for name, entry in lock.items():
        marker = REPO / "artifacts/esl_wrapper/deps" / name / ".source_sha256"
        if not marker.exists() or marker.read_text().strip() != entry["sha256"]:
            raise RuntimeError("missing dependency " + name + "; run tests/esl_wrapper/bootstrap.py")
    compiler = shutil.which("clang++")
    if not compiler:
        raise RuntimeError("clang++ is required")
    version = subprocess.check_output([compiler, "--version"], text=True).strip()
    overlay, _ = prepare()
    flags = [
        "-std=c++17", "-O3", "-g", "-ffp-contract=off", "-ferror-limit=20",
        "-Wno-deprecated-declarations", "-Wno-reorder", "-DFMT_HEADER_ONLY=1",
        "-D_LIBCPP_ENABLE_CXX17_REMOVED_UNARY_BINARY_FUNCTION",
        "-DOSCI", "-DRING_PERF", "-DRING_DEBUG", "-DCONNECT_KISDON_TILE=0",
        "-DENHANCE_RING_1=0", "-DENHANCE_RING_2=0",
        "-I" + str(REPO / "tests/soc_sim/platform"),
        "-I" + str(WRAPPER / "compat"),
        "-I" + str(HERE),
        "-I" + str(REPO / "include"),
        "-isystem", str(overlay),
        "-isystem", str(REPO / "artifacts/esl_wrapper/deps/boost"),
        "-isystem", str(REPO / "artifacts/esl_wrapper/deps/spdlog/include"),
        "-isystem", str(REPO / "artifacts/esl_wrapper/deps/toml11"),
        "-include", str(REPO / "tests/soc_sim/platform/prelude.h"),
    ]
    lib = sorted((REPO / "src").glob("*.cpp"))
    local = [HERE / n for n in HARNESS]
    lib_hashes = {str(s.relative_to(REPO)): run_3ddram.sha(s) for s in lib}
    local_hashes = {p.name: run_3ddram.sha(p) for p in local + [HERE / h for h in HEADERS]}
    # Library objects depend only on src/include/flags; harness objects also on local files.
    lib_sig = hashlib.sha256(json.dumps([originals, lib_hashes, flags, version], sort_keys=True).encode()).hexdigest()[:16]
    sig = hashlib.sha256(json.dumps([lib_sig, local_hashes], sort_keys=True).encode()).hexdigest()[:16]
    lib_dir = ARTIFACTS / "build" / ("lib_" + lib_sig)
    build_dir = ARTIFACTS / "build" / sig
    lib_dir.mkdir(parents=True, exist_ok=True)
    build_dir.mkdir(parents=True, exist_ok=True)
    exe = build_dir / "r4sim"
    items = [(s, lib_dir / (s.stem + ".o")) for s in lib] + [(s, build_dir / (s.stem + ".o")) for s in local]
    pending = [(s, o) for s, o in items if not o.exists()]

    def compile_one(item):
        source, obj = item
        log = obj.with_suffix(".compile.log")
        code = run_3ddram.run_cmd([compiler] + flags + ["-c", str(source), "-o", str(obj)], REPO, log, timeout=300)
        print(("built " if code == 0 else "FAILED ") + source.name, flush=True)
        return code

    with ThreadPoolExecutor(max_workers=jobs) as pool:
        codes = list(pool.map(compile_one, pending))
    if any(codes):
        raise RuntimeError("compile failed; see " + str(build_dir) + " and " + str(lib_dir))
    if not exe.exists():
        objs = [str(o) for _, o in items]
        if run_3ddram.run_cmd([compiler] + flags + objs + ["-o", str(exe)], REPO, build_dir / "link.log", timeout=300):
            raise RuntimeError("link failed; see " + str(build_dir / "link.log"))
    return exe


def generate(cfg: Path, reticles: int, pos: int, d2d: bool, weight: int, scheme: str = "doc", endpoint: str = "thr"):
    return gen_config_r4.write_all(cfg, reticles, pos, d2d, weight, scheme, endpoint)


def run_sim(exe: Path, cfg: Path, out: Path, sim_args, log: Path = None):
    """Run in a scratch cwd: the library writes *_Debug.txt/*_Perf.csv to cwd."""
    out.mkdir(parents=True, exist_ok=True)
    cmd = [str(exe), "--config", str(cfg), "--output", str(out)] + [str(a) for a in sim_args]
    t0 = time.time()
    with (log or out / "stdout.log").open("w") as fh:
        code = subprocess.call(cmd, cwd=str(out), stdout=fh, stderr=subprocess.STDOUT)
    return code, time.time() - t0, " ".join(cmd)


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--jobs", type=int, default=8)
    p.add_argument("--reticles", type=int, choices=(1, 4), default=1)
    p.add_argument("--pos", type=int, default=0, help="position of the single reticle (config r<pos>)")
    p.add_argument("--d2d", action="store_true", help="configs include the 14 D2D CS per reticle")
    p.add_argument("--d2d-weight", type=int, default=1)
    p.add_argument("--config", type=Path)
    p.add_argument("--output", type=Path, default=ARTIFACTS / "runs" / "manual")
    p.add_argument("--skip-hash", action="store_true")
    p.add_argument("--no-gen", action="store_true")
    p.add_argument("sim_args", nargs=argparse.REMAINDER)
    args = p.parse_args()
    if not args.skip_hash:
        run_3ddram.verify_originals()
    out = args.output.resolve()
    cfg = (args.config or out / "cfg").resolve()
    if not args.no_gen:
        meta = generate(cfg, args.reticles, args.pos, args.d2d, args.d2d_weight)
        for name, info in meta["per_reticle"].items():
            print(f"{name}: H lap {info['h_lap']} V lap {info['v_lap']}")
    exe = build(args.jobs, not args.skip_hash)
    extra = list(args.sim_args)
    if extra and extra[0] == "--":
        extra = extra[1:]
    sim = ["--reticles", args.reticles, "--pos0", args.pos if args.reticles == 1 else 0] + extra
    code, wall, cmd = run_sim(exe, cfg, out, sim)
    print(cmd)
    print(f"cwd {out}\nexit {code} in {wall:.1f}s", flush=True)
    return code


if __name__ == "__main__":
    sys.exit(main())
