# P-0198 smoke tables

Numbers are **smoke-only** (2 top dies). Do not rank.
Deterministic 3-seed tables are a **labeled reference** (`H-SMOKE-SEED-DEAD`).
Dest-shuffle 8-seed tables consume `inject_seed` (`H-DEST-SHUFFLE`).

| file | contents |
|---|---|
| `inference_new_arms.csv` | deterministic new arms × inference; makespan / worst / p99 vs `none` |
| `inject_wait_pooled.csv` | mean-then-ratio per die×ring; library cc/cw; 3DIO as `dio_top`/`dio_bot`; S0–S3 |
| `lib_all_on_starvation.csv` | rows that meet S0∧S1∧S2∧S3 |
| `outstanding_rel_to_none.csv` | dest-shuffle mean rel to none at os 16/128/512 with t 95% CI |
| `os512_starvation_line.csv` | os=512 S0–S3 per die×ring×dir×place（`aic_down_1x2` / `coc_down_1x2`） |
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
Pooling is per die and per ring, CS in physical order.
Library dir (`src/TNetwork.cpp:83-106`): cw downstream = last (higher CS),
cc downstream = first (lower CS). 3DIO halves are exported separately.
Starvation requires S0 (one die×ring) ∧ S1 (R−3SE>1.10 and ≥7/8 seeds R>1)
∧ S2 (downstream ≥ 1.0) ∧ S3 (downstream−upstream ≥ 0.5).
