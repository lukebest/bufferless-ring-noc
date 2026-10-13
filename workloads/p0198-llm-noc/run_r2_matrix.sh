#!/usr/bin/env bash
# r2 wrap-up matrix: every bootable top-3DIO candidate.
set -u
cd /workspace
SEEDS=20260903,20260911,20260923,20260931,20260941,20260953,20260967,20260979
PLACES=aic_down_1x2,coc_down_1x2
ARMS=none,sub_rr,lib_all_on
LOO=loo_no_subrr,loo_no_itag16,loo_no_iar,loo_no_exp_srcfc
CLASSES=(kv_decode p2p_act weight_reread tp_allreduce tp_allgather tp_reducescatter moe_alltoall mix_15_1)
GEN=workloads/p0198-llm-noc/generate.py
LOG=/workspace/out/p0198_r2/matrix.log
mkdir -p /workspace/out/p0198_r2
cls_args=()
for c in "${CLASSES[@]}"; do cls_args+=(--class "$c"); done

run_one() {
  local os="$1" arms="$2" out="$3"
  echo "==== $(date -u +%H:%M:%S) os=$os arms=$arms out=$out ====" | tee -a "$LOG"
  python3 "$GEN" --smoke --run --dest-shuffle --skip-done \
    --outstanding "$os" --baselines "$arms" --seeds "$SEEDS" \
    --top-3dio-place "$PLACES" --jobs 4 --output "$out" \
    "${cls_args[@]}" | tee -a "$LOG"
  echo "==== rc=$? $(date -u +%H:%M:%S) done $out ====" | tee -a "$LOG"
}

run_one 16  "$ARMS" /workspace/out/p0198_r2_os16
run_one 128 "$ARMS" /workspace/out/p0198_r2_os128
run_one 512 "$ARMS" /workspace/out/p0198_r2_os512
run_one 128 "$LOO"  /workspace/out/p0198_r2_loo128
run_one 512 "$LOO"  /workspace/out/p0198_r2_loo512

echo "==== ANALYZE $(date -u +%H:%M:%S) ====" | tee -a "$LOG"
python3 workloads/p0198-llm-noc/analyze_signoff.py \
  /workspace/out/p0198_r2_os16/smoke_results.json \
  /workspace/out/p0198_r2_os128/smoke_results.json \
  /workspace/out/p0198_r2_os512/smoke_results.json \
  /workspace/out/p0198_r2_loo128/smoke_results.json \
  /workspace/out/p0198_r2_loo512/smoke_results.json \
  --out workloads/p0198-llm-noc/tables | tee -a "$LOG"
echo "==== ALL DONE $(date -u +%H:%M:%S) ====" | tee -a "$LOG"
