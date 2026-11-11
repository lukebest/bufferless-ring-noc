#!/bin/bash
# Unit test of srcfc_dfw.h, then the differential check against soc_sim (same flags as run_soc.py).
set -euo pipefail
R=$(cd "$(dirname "$0")/../../.." && pwd)
D="$R/docs/srcfc_ca_model/srcfc_dfw"
clang++ -std=c++17 -O2 -Wall -Wextra -Werror -I "$D" "$D/test_srcfc_dfw.cpp" -o /tmp/test_srcfc_dfw
/tmp/test_srcfc_dfw
clang++ -std=c++17 -O2 -Wno-deprecated-declarations -Wno-reorder -DFMT_HEADER_ONLY=1 \
  -D_LIBCPP_ENABLE_CXX17_REMOVED_UNARY_BINARY_FUNCTION -DOSCI -DRING_PERF -DRING_DEBUG \
  -DCONNECT_KISDON_TILE=0 -DENHANCE_RING_1=0 -DENHANCE_RING_2=0 \
  -I"$R/tests/soc_sim/platform" -I"$R/tests/esl_wrapper/compat" -I"$R/tests/soc_sim" -I"$R/include" \
  -isystem "$R/artifacts/esl_wrapper/deps/boost-pointer-safe" -isystem "$R/artifacts/esl_wrapper/deps/boost" \
  -isystem "$R/artifacts/esl_wrapper/deps/spdlog/include" -isystem "$R/artifacts/esl_wrapper/deps/toml11" \
  -include "$R/tests/soc_sim/platform/prelude.h" -I "$D" "$D/diff_vs_soc_sim.cpp" -o /tmp/diff_srcfc_dfw
/tmp/diff_srcfc_dfw
