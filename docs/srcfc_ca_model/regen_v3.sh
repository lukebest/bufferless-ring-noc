#!/usr/bin/env bash
# Regenerate every *_v3.json of docs/srcfc_ca_model from out/*_v3 (+ out/la_wfix, out/noc_la_abl_v3).
#   bash /home/lukeliu/Work/bufferless-ring-noc/docs/srcfc_ca_model/regen_v3.sh
# Pure data scripts (no simulation, no matplotlib); safe to re-run while batches are still running.
# Order: data (shared helpers + seed-0 table), robust (4 ops multi-seed), coll, misc (load curve / sweep / scopes), la_abl.
# Env hooks: V3_OUT_ROOT (out dir), V3_JSON_DIR (json output dir). Log of each step: $LOG_DIR (default /tmp/regen_v3).
set -u
D="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PY="${PYTHON:-python3}"
LOG_DIR="${LOG_DIR:-/tmp/regen_v3}"
mkdir -p "$LOG_DIR"
rc=0
cd "$D" || exit 1
for s in make_data_v3 make_robust_v3 make_coll_v3 make_misc_v3 make_la_abl_v3; do
  echo "=== $s"
  if MPLCONFIGDIR="${MPLCONFIGDIR:-/tmp/mpl}" "$PY" "$D/$s.py" >"$LOG_DIR/$s.log" 2>&1; then
    grep -E '^(wrote|\[complete\]|\[seed0\]|\[uarch\]|\[consistency\]|\[write la16 fix\])' "$LOG_DIR/$s.log"
  else
    echo "FAILED: $s (see $LOG_DIR/$s.log)"; tail -20 "$LOG_DIR/$s.log"; rc=1
  fi
done
exit $rc
