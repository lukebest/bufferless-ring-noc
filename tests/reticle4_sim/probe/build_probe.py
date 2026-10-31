#!/usr/bin/env python3
"""Build probe_multi with the same flags/deps as tests/3ddram_soc_sim/run_3ddram.py."""
import hashlib, shutil, subprocess, sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
HERE = Path(__file__).resolve().parent
REPO = HERE.parents[2]
WRAPPER = REPO / "tests/esl_wrapper"
sys.path.insert(0, str(WRAPPER))
from prepare_boost import prepare  # noqa: E402
sys.path.insert(0, str(REPO / "tests/3ddram_soc_sim"))
import run_3ddram  # noqa: E402

def main():
    run_3ddram.verify_originals()
    cxx = shutil.which("clang++")
    overlay, _ = prepare()
    flags = ["-std=c++17", "-O3", "-g", "-ffp-contract=off", "-ferror-limit=20", "-Wno-deprecated-declarations",
             "-Wno-reorder", "-DFMT_HEADER_ONLY=1", "-D_LIBCPP_ENABLE_CXX17_REMOVED_UNARY_BINARY_FUNCTION",
             "-DOSCI", "-DRING_PERF", "-DRING_DEBUG", "-DCONNECT_KISDON_TILE=0", "-DENHANCE_RING_1=0", "-DENHANCE_RING_2=0",
             "-I" + str(REPO / "tests/soc_sim/platform"), "-I" + str(WRAPPER / "compat"), "-I" + str(HERE),
             "-I" + str(REPO / "include"), "-isystem", str(overlay),
             "-isystem", str(REPO / "artifacts/esl_wrapper/deps/boost"),
             "-isystem", str(REPO / "artifacts/esl_wrapper/deps/spdlog/include"),
             "-isystem", str(REPO / "artifacts/esl_wrapper/deps/toml11"),
             "-include", str(REPO / "tests/soc_sim/platform/prelude.h")]
    out = REPO / "artifacts/reticle4_sim/probe/build"
    out.mkdir(parents=True, exist_ok=True)
    srcs = sorted((REPO / "src").glob("*.cpp")) + [HERE / "probe_multi.cpp"]
    sig = hashlib.sha256(" ".join(flags).encode()).hexdigest()[:8]
    objs = []; todo = []
    for s in srcs:
        o = out / f"{s.stem}.{sig}.o"
        objs.append(o)
        if s.name == "probe_multi.cpp" or not o.exists(): todo.append((s, o))
    def one(it):
        s, o = it
        r = subprocess.run([cxx] + flags + ["-c", str(s), "-o", str(o)], capture_output=True, text=True)
        if r.returncode: print(r.stderr[-3000:])
        return r.returncode
    with ThreadPoolExecutor(8) as p: codes = list(p.map(one, todo))
    if any(codes): sys.exit(1)
    exe = out / "probe_multi"
    r = subprocess.run([cxx] + flags + [str(o) for o in objs] + ["-o", str(exe)], capture_output=True, text=True)
    if r.returncode: print(r.stderr[-3000:]); sys.exit(1)
    print(exe)
main()
