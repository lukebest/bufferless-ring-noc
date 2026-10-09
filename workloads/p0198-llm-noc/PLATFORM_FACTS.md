# P-0198 / P-0221 platform facts

Pinned to `cursor/p0198-llm-noc-baseline-aa90` at **5c0c42931f82437780dfcbe5d883aeb0aaf6b7bb**. Line
numbers match that tree. Differences from `89f9c88` are called out.
This pin supersedes `1c63696`.

**Design-verification finding (verified):** without `--sub-rr`,
`pick_sub` always returns 0, so Dat1 and Rsp1 sit idle. None of the 11
baseline configs at `89f9c88` set `sub_rr`. Every arm through that SHA
used Dat0 only. At `89f9c88` `pick_sub` is `Endpoint.h:193-196` (the
user-cited ~180-181 lines are `take_wr`). Same code on this branch.

**`lib_all_on` future-card baseline:** `--sub-rr` + `experiment_srcfc` +
`--itag-threshold 16` + `--leaf-tag on` + `--insert-after-removal off`.
i-tag 16 is the lowest seed-mean makespan of {8,16,32,64} across the
10 inference+counter classes × 3 seeds (grand class-mean 2801.7 ns vs
none 2844.5 / itag_8 2839.1 / itag_32 2876.1 / itag_64 2843.5). Uturn
defaults OFF. `sub_rr` defaults OFF → Dat0 only.

## Downstream starvation with `lib_all_on` (3 seeds)

Wait = `m_inputFailCntList / m_niInputCnt` per AIC CS
(`inject_wait.py`; source `C/out/core_ring_counts.csv`). Downstream =
last AIC CS vs first AIC CS on that ring (CS order
`0,2,4,6,8,11,13,15,17,19`). Dump: `/workspace/out/p0198_liball`.

**Seed spread on this 2-die smoke bbox is zero:** all three seeds
(`20260903`, `20260911`, `20260923`) produced identical makespans and
identical wait vectors for every class × arm in this matrix.

| Ring | Starve? | Evidence (`lib_all_on`) | vs `none` |
|---|---|---|---|
| top **Req 0** | **YES** | uniform last/first **1.702** (first 0.135 → last 0.229 cyc); 18/18 uniform (class,seed,die). Seeds all 1.702. | none uniform last/first 5.917 |
| top **Req 1** | **YES** | uniform last/first **2.479** (first 0.115 → last 0.240); 18/18. Seeds all 2.479. | none 6.200 |
| top **Dat 0** | **NO** | last/first **0.760** (first 8.32 → last 7.36). Uniform reads inject 0 Dat. Collectives have high absolute wait but not a last>first ramp (15/42). | none last/first 1.835 (YES on collectives) |
| top **Dat 1** | **NO** | last/first **0.559** (first 6.60 → last 6.11). Uniform 0. Collectives 12/42. | none 1.283 (NO overall) |
| top **Rsp 0** | **NO** | AIC inject wait 0 (AIC does not inject Rsp). | same |
| top **Rsp 1** | **NO** | same | same |
| top **Snp 0** | **NO** | AIC inject wait 0. This round’s knobs do not route through Snp. | same |
| top **Snp 1** | **NO** | same | same |

So: **Req rings still show downstream starvation** with the library all
on (ratio smaller than `none` but last>first on every uniform seed).
**Dat rings do not** show a last>first gradient (wait is high on
collectives, peaked mid-ring). **Rsp/Snp:** no AIC inject-wait signal.

## Subchannel use (verified)

| Fact | Value | Source | vs `89f9c88` |
|---|---|---|---|
| `sub_rr` default | **false** | `tests/soc_sim/platform/Endpoint.h:72`; `soc.h:85`; `soc_main.cpp:28` | same |
| `pick_sub` when `!sub_rr` | always sub **0** (or −1 if no credit) | `Endpoint.h:193-196` | same code; at `89f9c88` these were also `:193-196` (not 180–181; those lines are `take_wr`) |
| Subchannel counts | Req 1 / Rsp 2 / Snp 1 / Dat 2 | `soc.cpp:39` `kSubs`; `gen_config.py` `sub_channel_cnt` | same |
| Consequence | Dat1 and Rsp1 idle unless `--sub-rr` | `Endpoint.h:195-196` + `kSubs` | same |
| 11 baselines at `89f9c88` | none set `sub_rr` | `git ls-tree 89f9c88 workloads/p0198-llm-noc/configs/` | **every arm through that SHA used Dat0 only** |
| `--sub-rr` flag | existing; `run_soc.py` forwards to `soc_sim` | `run_soc.py` `--sub-rr`; `soc_main.cpp` `--sub-rr` | unused by P-0198 configs until `sub_rr` arm |

## U-turn

| Fact | Value | Source |
|---|---|---|
| UturnConnect default | **OFF** | `gen_config.py` `--uturn-connect` store_true; `run_soc.py` same; `none` does not pass it |
| When on | unused CS only | `gen_config.py` `uturn_connect_line` |

## insertAfterRemoval

| Fact | Value | Source |
|---|---|---|
| Device-port default | **true** (AIC/COC/HA/3DIO) | `gen_config.py` `write_port_tomls`; `docs/port_ha.toml:2`; `docs/port_3dio.toml:2`; `docs/noc_setup.md:370` |
| SLLC / ChangeRing | always **true** | `src/TPortConfig.cpp:61` (`l1SwapEn=true` assert). Not flipped by `--insert-after-removal off`. |
| Off arm | `--insert-after-removal off` | new CLI over the existing TOML field (not a ring-model edit) |

## Leaf-tag / experiment_srcfc / i-tag

See `PHYSICAL_ASSUMPTIONS.md` §8, §11, §12. Defaults: leaf-tag **on**, itag **64**, `experiment_srcfc` **off**, hardware `srcfc` **off**.
