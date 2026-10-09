# P-0198 smoke tables

Numbers are **smoke-only** (2 top dies). Do not rank.
Deterministic 3-seed tables are a **labeled reference** (`H-SMOKE-SEED-DEAD`).
Dest-shuffle 8-seed tables consume `inject_seed` (`H-DEST-SHUFFLE`).

| file | contents |
|---|---|
| `inference_new_arms.csv` | deterministic new arms × inference; makespan / worst / p99 vs `none` |
| `inject_wait_pooled.csv` | mean-then-ratio first/last; ∞ and 0/0 columns; cc/cw/sum; aic/ha/dio |
| `lib_all_on_starvation.csv` | lib_all_on slice of the pooled table |
| `dest_shuffle_spread.csv` | 8-seed mean/sd/min/max makespan + deterministic reference |
| `dest_shuffle_rel_to_none.csv` | dest-shuffle mean rel to none; audit T call |
| `loo_vs_sub_rr.csv` | leave-one-out vs sub_rr ON |
| `outstanding_fc_os.csv` | outstanding 16/128/512 + `fc_blocked` |
| `inject_wait_by_cs.csv` | older per-CS AIC-only dump (deterministic reference) |
| `inject_wait_ring_summary.csv` | older ratio-of-ratios table (superseded by `pool.py`) |
| `one_lap_times.csv` | sum of generated Link LAT fields |

Wait = blocked cycles per successful injection (`wait_cc` / `wait_cw`).
`wait_ratio_cc_plus_cw` is (cc+cw)/succ, a ratio, not cycles.
`cs_mean_second_largest` is the 2nd-largest CS mean (not a per-attempt p99).
Pooling is `mean(last)/mean(first)` in `../pool.py`.
