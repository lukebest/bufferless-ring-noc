#!/usr/bin/env python3
"""Build and run the 6H8V 3D-DRAM harness on src/ ChiRingFabric."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
WRAPPER = REPO / "tests/esl_wrapper"
ARTIFACTS = REPO / "artifacts/3ddram_soc_sim"
sys.path.insert(0, str(WRAPPER))
from prepare_boost import prepare  # noqa: E402


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def expected_sources():
    manifest = json.loads((REPO / "provenance/esl-2026-09-15.json").read_text())
    expected = {item["path"]: item["sha256"] for item in manifest["files"]}
    for name in ("provenance/esl-2026-09-22-tagext.json", "provenance/esl-2026-10-20-innerswitch.json", "provenance/esl-2026-10-20-endpoint.json", "provenance/esl-2026-10-21-routehint.json"):
        path = REPO / name
        if not path.exists():
            continue
        patch = json.loads(path.read_text())
        for item in patch["files"]:
            expected[item["path"]] = item["sha256"]
    return expected


def verify_originals():
    expected = expected_sources()
    bad = [path for path, digest in expected.items() if sha(REPO / path) != digest]
    if bad:
        raise RuntimeError("source hash mismatch: " + ", ".join(bad))
    return expected


def run_cmd(command, cwd, log_path, timeout=600):
    log_path.parent.mkdir(parents=True, exist_ok=True)
    with log_path.open("w") as log:
        proc = subprocess.run(command, cwd=cwd, stdout=log, stderr=subprocess.STDOUT, timeout=timeout)
    return proc.returncode


def build(jobs: int, check_hash: bool):
    originals = verify_originals() if check_hash else expected_sources()
    lock = json.loads((WRAPPER / "dependencies.json").read_text())
    for name, entry in lock.items():
        marker = REPO / "artifacts/esl_wrapper/deps" / name / ".source_sha256"
        if not marker.exists() or marker.read_text().strip() != entry["sha256"]:
            raise RuntimeError("missing dependency " + name + "; run tests/esl_wrapper/bootstrap.py")
    compiler = shutil.which("clang++")
    if not compiler:
        raise RuntimeError("clang++ is required")
    version = subprocess.check_output([compiler, "--version"], text=True).strip()
    overlay, boost_profile = prepare()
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
    sources = sorted((REPO / "src").glob("*.cpp")) + [HERE / "soc3d.cpp", HERE / "soc3d_main.cpp"]
    local = {str(p.relative_to(REPO)): sha(p) for p in (HERE / "soc3d.cpp", HERE / "soc3d.h", HERE / "soc3d_main.cpp")}
    src_hashes = {str(s.relative_to(REPO)): sha(s) for s in sources}
    signature = hashlib.sha256(json.dumps(
        [originals, local, src_hashes, flags, version], sort_keys=True).encode()).hexdigest()
    build_dir = ARTIFACTS / "build" / signature[:16]
    build_dir.mkdir(parents=True, exist_ok=True)
    exe = build_dir / "3ddram_soc_sim"
    objs = []
    pending = []
    for source in sources:
        obj = build_dir / (source.stem + ".o")
        objs.append(obj)
        if not obj.exists():
            pending.append((source, obj))

    def compile_one(item):
        source, obj = item
        log = build_dir / (source.stem + ".compile.log")
        code = run_cmd([compiler] + flags + ["-c", str(source), "-o", str(obj)], REPO, log, timeout=180)
        print(("built " if code == 0 else "FAILED ") + source.name, flush=True)
        return code

    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(max_workers=jobs) as pool:
        codes = list(pool.map(compile_one, pending))
    if any(codes):
        raise RuntimeError("compile failed; see " + str(build_dir))
    if not exe.exists():
        if run_cmd([compiler] + flags + [str(o) for o in objs] + ["-o", str(exe)], REPO, build_dir / "link.log", timeout=180):
            raise RuntimeError("link failed; see " + str(build_dir / "link.log"))
    (build_dir / "build.json").write_text(json.dumps({"exe": str(exe), "compiler": version}, indent=2) + "\n")
    return exe


def sim_scheme(scheme: str) -> str:
    if scheme.startswith("dist_i"):
        return "dist"
    return scheme


def generate(cfg: Path, scheme: str, endpoint: str):
    subprocess.check_call([
        sys.executable, str(HERE / "gen_config.py"),
        "--output", str(cfg), "--scheme", scheme, "--endpoint", endpoint,
    ])


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--jobs", type=int, default=8)
    p.add_argument("--scheme", default="doc")
    p.add_argument("--endpoint", choices=("thr", "cap"), default="thr")
    p.add_argument("--config", type=Path)
    p.add_argument("--output", type=Path, default=ARTIFACTS / "runs" / "manual")
    p.add_argument("--mode", choices=("probe", "sim"), default="sim")
    p.add_argument("--skip-hash", action="store_true")
    p.add_argument("--no-gen", action="store_true")
    p.add_argument("--multi-routes", default="", help="probe only: p01 or fixed")
    p.add_argument("sim_args", nargs=argparse.REMAINDER)
    args = p.parse_args()
    if not args.skip_hash:
        verify_originals()
    cfg = (args.config or (ARTIFACTS / "cfg" / args.scheme)).resolve()
    out = args.output.resolve()
    out.mkdir(parents=True, exist_ok=True)
    if not args.no_gen:
        generate(cfg, args.scheme, args.endpoint)
    exe = build(args.jobs, not args.skip_hash)
    if args.mode == "probe":
        cmd = [str(exe), "--mode", "probe", "--config", str(cfg), "--output", str(out), "--fix-routes"]
        if args.scheme in ("cmaspace", "distspace"):
            cmd += ["--multi-routes", args.multi_routes or "p01"]
    else:
        extra = list(args.sim_args)
        if extra and extra[0] == "--":
            extra = extra[1:]
        cmd = [str(exe), "--mode", "sim", "--config", str(cfg), "--output", str(out),
               "--scheme", sim_scheme(args.scheme)] + extra
    if not cfg.is_absolute() or not out.is_absolute():
        raise RuntimeError("config and output paths must be absolute")
    print(" ".join(cmd), flush=True)
    print(f"cwd {out}", flush=True)
    t0 = time.time()
    # Debug and perf logs (dram3d_*_Debug.txt, *_Perf.csv, dram3d_router_*.txt,
    # dram3d_status.txt) are opened relative to the process cwd. Run inside the
    # output directory so they do not overwrite the copies committed at the repo root.
    code = subprocess.call(cmd, cwd=str(out))
    print(f"exit {code} in {time.time()-t0:.1f}s", flush=True)
    return code


if __name__ == "__main__":
    sys.exit(main())
