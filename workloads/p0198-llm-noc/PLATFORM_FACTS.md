# P-0198 / P-0221 platform facts

Pinned to `cursor/p0198-llm-noc-baseline-aa90` (SHA filled after the
final push of this turn). Line numbers match that tree. Differences
from `89f9c88` are called out.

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
