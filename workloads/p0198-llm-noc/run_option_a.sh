#!/usr/bin/env bash
# Captain 18:21 CST option A: ring/hier collectives + root sweep, os=512.
# Two hangs, lib_all_on vs none, 8 dest-shuffle seeds. No 12+2.
set -u
cd /workspace
SEEDS=20260903,20260911,20260923,20260931,20260941,20260953,20260967,20260979
PLACES=aic_down_1x2,rsv_up_plus_down
GEN=workloads/p0198-llm-noc/generate.py
LOG=/workspace/out/p0198_optA/option_a.log
mkdir -p /workspace/out/p0198_optA

run_one() {
  local arms="$1" out="$2"
  echo "==== $(date -u +%H:%M:%S) option-A arms=$arms out=$out ====" | tee -a "$LOG"
  python3 "$GEN" --smoke --run --option-a --dest-shuffle --skip-done \
    --outstanding 512 --baselines "$arms" --seeds "$SEEDS" \
    --top-3dio-place "$PLACES" --jobs 4 --output "$out" | tee -a "$LOG"
  echo "==== rc=$? $(date -u +%H:%M:%S) done $out ====" | tee -a "$LOG"
}

run_one lib_all_on /workspace/out/p0198_optA_lib
run_one none       /workspace/out/p0198_optA_none

echo "==== ANALYZE option-A $(date -u +%H:%M:%S) ====" | tee -a "$LOG"
python3 workloads/p0198-llm-noc/analyze_option_a.py \
  /workspace/out/p0198_optA_lib/smoke_results.json \
  /workspace/out/p0198_optA_none/smoke_results.json \
  --out /workspace/workloads/p0198-llm-noc/tables | tee -a "$LOG"
echo "==== OPTION A DONE $(date -u +%H:%M:%S) ====" | tee -a "$LOG"
