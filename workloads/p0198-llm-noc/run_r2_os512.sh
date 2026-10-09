#!/usr/bin/env bash
# Critical path: os=512 dest-shuffle, both bootable 3DIO places.
# lib_all_on first (main starvation answer), then none (S0–S3 list).
set -u
cd /workspace
SEEDS=20260903,20260911,20260923,20260931,20260941,20260953,20260967,20260979
PLACES=aic_down_1x2,coc_down_1x2
CLASSES=(kv_decode p2p_act weight_reread tp_allreduce tp_allgather tp_reducescatter moe_alltoall mix_15_1)
GEN=workloads/p0198-llm-noc/generate.py
LOG=/workspace/out/p0198_r2/os512.log
mkdir -p /workspace/out/p0198_r2
cls_args=()
for c in "${CLASSES[@]}"; do cls_args+=(--class "$c"); done

run_one() {
  local arms="$1" out="$2"
  echo "==== $(date -u +%H:%M:%S) os=512 arms=$arms out=$out ====" | tee -a "$LOG"
  python3 "$GEN" --smoke --run --dest-shuffle --skip-done \
    --outstanding 512 --baselines "$arms" --seeds "$SEEDS" \
    --top-3dio-place "$PLACES" --jobs 4 --output "$out" \
    "${cls_args[@]}" | tee -a "$LOG"
  echo "==== rc=$? $(date -u +%H:%M:%S) done $out ====" | tee -a "$LOG"
}

run_one lib_all_on /workspace/out/p0198_r2_os512_lib
run_one none       /workspace/out/p0198_r2_os512_none

echo "==== ANALYZE os512 $(date -u +%H:%M:%S) ====" | tee -a "$LOG"
python3 workloads/p0198-llm-noc/analyze_signoff.py \
  /workspace/out/p0198_r2_os512_lib/smoke_results.json \
  /workspace/out/p0198_r2_os512_none/smoke_results.json \
  --out /workspace/out/p0198_r2/tables_os512 | tee -a "$LOG"
echo "==== OS512 DONE $(date -u +%H:%M:%S) ====" | tee -a "$LOG"
