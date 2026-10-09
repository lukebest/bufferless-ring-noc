# P-0198 smoke tables

Numbers are **smoke-only** (2 top dies, outstanding 16). Do not rank.
Three inject seeds are listed in the jobs; they are identical
(`H-SMOKE-SEED-DEAD`) and are not a confidence interval.

| file | contents |
|---|---|
| `inference_new_arms.csv` | new arms × inference classes; makespan / worst / p99 vs `none` |
| `inference_new_arms.md` | same table, PR/README format |
| `inject_wait_by_cs.csv` | per-CS mean wait (all new arms, seed 20260903, both top dies) |
| `inject_wait_none_vs_liball_kv_decode.csv` | same, `none` vs `lib_all_on` on `kv_decode` only |
| `inject_wait_ring_summary.csv` | per-ring first/last/ratio/slope/p99-of-CS-means |
| `inject_wait_gradient_oneline.csv` | one row per arm×pool×channel×ring; starvation call |
| `one_lap_times.csv` | sum of generated `Link … LAT` fields vs director 42 / 72–76 / 132/148/152 |

Wait = `m_inputFailCntList / m_niInputCnt` via `../inject_wait.py`.
`p99_of_cs_means` is the 99th percentile of the 10 CS-mean waits on that
ring. Per-attempt p99 is not in `core_ring_counts.csv`.
