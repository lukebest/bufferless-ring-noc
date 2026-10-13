# P-0198 physical parameters the simulation actually uses

Audit table: every capacity, bit-width, ring count, buffer/queue depth,
outstanding limit, flit/txn size, link width, and latency-class number that
`tests/soc_sim` consumes for this baseline. **Value = what the harness writes
or reads at run time**, not every number that appears in a hardware doc.

Columns:

- **Sim value** — used by this tree’s soc_sim for P-0198 jobs.
- **In-repo source** — `file:line` of the binding (code constant, `gen_config.py`
  write, or copied doc). A second line cites the document the binding claims.
- **Kind** — `doc` (copied from a setup/doc file), `code` (C++/Python constant
  with no matching doc), or `inference` (`gen_config.py` ASSUMPTIONS / named
  inference rule). Conflicts are spelled out.

Line numbers are for `cursor/p0198-llm-noc-baseline-aa90` at **b46b71d5e0439931c0005def2e1d584f3558c096**
(see `PLATFORM_FACTS.md`). This pin supersedes `5c0c429` / `905f57d`.
Paths without a directory are under `tests/soc_sim/` unless noted.
`include/` and `src/` are the locked ChiRingFabric; this table does not
propose changing them. Diffs vs `89f9c88` that matter for reading older
smoke numbers: `sub_rr` was already default-off / Dat0-only then
(same `Endpoint.h:72,193-196`); `--leaf-tag`, `--insert-after-removal`,
and the `lib_all_on` / `sub_rr` / `iar_false` configs were added later.

## 1. Envelope topology

| Parameter | Sim value | In-repo source | Kind |
|---|---|---|---|
| Top dies (envelope) | 12 | `tests/soc_sim/platform/TDaw.h++:21` `kSocTopDieCount`; `docs/topology.md:6` and `:19` | doc |
| Bottom dies (envelope) | 2 | `TDaw.h++:22` `kSocBottomDieCount`; `docs/topology.md:7` and `:20` | doc |
| Top die IDs | 1–6, 8–13 | `TDaw.h++:29-30`; `docs/topology.md:19` | doc |
| Bottom die IDs | 0, 7 | `TDaw.h++:31`; `docs/topology.md:20` | doc |
| Port encoding | `die<<16 \| port` | `TDaw.h++:3` (comment); `gen_config.py:35` ASSUMPTIONS[1] | doc |
| AIC cores used per top die | 10 (ports `0x0–0x13` even+odd) | `soc.cpp:564` `for (c = 0; c < 10)`; `gen_config.py:348-353` `aic_map` | inference (`gen_config.py:44` / ASSUMPTIONS[10]: ConnectDev table, not `Core_num=24`) |
| Doc `Core_num` | 24 — **not used** | `docs/hardware_setup.md:24`; conflict `gen_config.py:616` | doc unused |
| HA per bottom | 96 | `TDaw.h++:26` `kHaCount`; `docs/bottom_manyring.csv` ConnectDev HA | doc |
| HA per partition | 6 | `TDaw.h++:27` `kHaPerPartition` | inference (used at `TDaw.h++:164`) |
| HA partitions | 16 (`96/6`) | `TDaw.h++:164` `ha_raw / kHaPerPartition`; `gen_config.py:40` “all 16 rows” | inference |
| Top 3DIO ports / die | 8 (`0x50–0x57`) | `TDaw.h++:24` `kTop3dioPerDie`; `docs/topology.md:80-83` | doc |
| Top 3DIO ConnectDev | **candidate, not a silent pick**. Doc is contradictory: `docs/noc_setup.md:436` (7.2) says no top ConnectDev; `docs/topology.md:80` lists `0x50–0x57`; `docs/noc_setup.md:137` says devices hang UP. `TMultiRing.cpp:527-529` asserts if the port is missing; `TCrossStation.cpp:181` asserts a second UP on the same CS; `TBridge.cpp:502` asserts if dst 3DIO is not in the router. `--top-3dio-place` selects a candidate (`gen_config.py` `TOP_3DIO_PLACES`); bootable candidates are run. The old silent hang (1×2 DOWN on AIC CS `0,2,4,6,8,11,13,15`) is `aic_down_1x2`. **`rsv_up_plus_down` is not in the r2 audit table.** Closest bootable reading of “reserved-CS 9/10/20 UP + DOWN 1×2 for the rest”: ports `0x50–0x52` UP 1×2 on CS 9/10/20 (`noc_setup.md:90`) + `0x53–0x57` DOWN 1×2 on AIC CS 0,2,4,6,8 (`:123-124`). `reserved_up_1x2` alone crashes `TBridge.cpp:502`. 假设 `H-RSV-UP-PLUS-DOWN`. | inference / model-forced |
| Bottom 3DIO idx | 48 idx × 2 ports | `TDaw.h++:25` `kBottom3dioCount`; `gen_config.py:38`; `docs/bottom_manyring.csv` | inference vs `docs/topology.md:136` “48 ports” / `docs/noc_setup.md:283` “64” — conflict `gen_config.py:617,619` |
| Smoke `--top-dies` | 2 | `workloads/p0198-llm-noc/generate.py:99` `top_dies: 2` | code (smoke bbox; envelope is 12) |
| Smoke `--inject-seed` | passed, unused | `generate.py:105,179-180`; `run_soc.py:257-258`; `TrafficGen.h:82,166`. Consumed only if `open_loop` or `hotspot_frac>0` (`TrafficGen.h:410-411,460`). | code (`H-SMOKE-SEED-DEAD`) |

## 2. Clocks / time base

| Parameter | Sim value | In-repo source | Kind |
|---|---|---|---|
| Sim step | 0.2 ns | `tests/soc_sim/platform/Endpoint.h:18` `kSimStepNs` | code (time base only) |
| Top NoC | 2.5 GHz (0.4 ns) | `Endpoint.h:19`; `gen_config.py:606`; `docs/noc_setup.md:168,485` | doc |
| Bottom NoC | 1.8 GHz | `Endpoint.h:20`; `gen_config.py:607`; `docs/noc_setup.md:309,499` | doc |
| AIC clock used | 1.5 GHz | `Endpoint.h:21`; `gen_config.py:608`; `docs/noc_setup.md:169,486` | doc |
| AIC clock conflicts (unused) | 1.6 / 1.65 / 2.0 GHz | `docs/hardware_setup.md:22` (1.6); `:56` (1650 MHz); conflict string `gen_config.py:615` | doc unused |
| HA clock used | 1.8 GHz | `Endpoint.h:22`; `gen_config.py:609`; `docs/noc_setup.md:311,502` | doc |
| HA clock unused | 2.2 GHz | `docs/hardware_setup.md:206`; `docs/noc_setup.md:170,488`; `gen_config.py:611` | doc unused |
| Mux / 3DIO | 2.5 GHz | `Endpoint.h:23`; `gen_config.py:610`; `docs/noc_setup.md:414` `p_frequency 2.5` | doc |

## 3. CHI transaction / flit / beat

| Parameter | Sim value | In-repo source | Kind |
|---|---|---|---|
| CHI request / txn size | 512 B | `TrafficGen.h:67` default; `soc_main.cpp:24`; `docs/hardware_setup.md:57`; `workloads/p0198-llm-noc/catalog.json:10-11` | doc |
| Beat / flit payload | 64 B | `Endpoint.h:29` `kBeatBytes`; `docs/noc_setup.md:166` `ai_flit_min_size 64` (top) | doc |
| Bottom `ai_flit_min_size` | 128 — **not used** | `docs/noc_setup.md:307`; conflict `gen_config.py:618` | doc unused |
| Beats / txn | `512/64 = 8` | `soc.cpp:445,549`; `TrafficGen.h:69` default | inference |
| Subchannels req/rsp/snp/dat | 1 / 2 / 1 / 2 | `soc.cpp:39` `kSubs`; `gen_config.py:344,621`; `docs/noc_setup.md:41,84` | doc |
| CHIPort default RX capacity | 1 (before `configure_rx`) | `tests/soc_sim/platform/CHIPort.h:207` `Lane::receive_capacity` | code |

## 4. Outstanding, trackers, smoke caps

| Parameter | Sim value | In-repo source | Kind |
|---|---|---|---|
| Envelope read outstanding | 512 | `TrafficGen.h:145-148` (`128×4`); `docs/hardware_setup.md:60` | **推导** (`128+128+128+128`) |
| Envelope write outstanding | 256 | `TrafficGen.h:148` (`64×4`); `docs/hardware_setup.md:61` | **推导** (`64+64+64+64`) |
| Smoke outstanding | 16 | `catalog.json:45-48` `outstanding.smoke`; `generate.py:102` | code (M-5 README smoke; not envelope) |
| HA request trackers | 512 | `Endpoint.h:26` `kHaTrackers`; `docs/hardware_setup.md:163` `p_req_mem_size` | doc |
| HA RX depths req/rsp/snp/dat | 10 / 13 / 10 / 13 | `Endpoint.h:132-136`; `docs/hardware_setup.md:149-152` | doc |
| HA TX depths req/rsp/snp/dat | 17 / 16 / 16 / 20 | `Endpoint.h:148-151`; `docs/hardware_setup.md:153-156` | doc |
| Non-HA TX queue cap | 64 / channel | `Endpoint.h:283` `tx_depth_` default | code (no doc) |
| AIC/COC RX credit depth | 4 | `Endpoint.h:28` `kTerminalRx` only. Comment: “esl_wrapper contract; no AIC RX depth in the docs.” No `hardware_setup` / `noc_setup` row. | **推断** (code constant, no hardware doc) |
| 3DIO RX/TX buffer (endpoint) | 5 | `Endpoint.h:27` `kDioBuffer`; `Mux3dio.h:23`; `run_soc.py:224`; `docs/noc_setup.md:414` | doc |

## 5. Bandwidth (token bucket, not a wire)

| Parameter | Sim value | In-repo source | Kind |
|---|---|---|---|
| AIC rd/wr | 600 B/ns (= 600 GB/s / port) | `Endpoint.h:24`; `docs/hardware_setup.md:58-59` | doc |
| HA rd/wr | 134 B/ns | `Endpoint.h:25`; `docs/hardware_setup.md:106` | doc |
| BW burst cap | 4 device clocks × rate | `Endpoint.h:166-168` | inference (not in docs) |
| HBM access latency | 0 | `gen_config.py:49` ASSUMPTIONS[15] “HBM access latency is 0 because no document gives it.” `Endpoint.h:290` comment matches. | **推断** (no hardware doc) |

## 6. Rings, CS counts, routing

| Parameter | Sim value | In-repo source | Kind |
|---|---|---|---|
| Top rings | 2 (both H) | `gen_config.py:345-346`; `docs/noc_setup.md:85-86`; `docs/topology.md:63-68` | doc |
| Top CS / ring | 21 | `docs/noc_setup.md:97,102` `CS_NUM 21`; writer `gen_config.py:19` `TOP_CS` | doc |
| Bottom rings | 28 (12 H + 16 V) | `docs/bottom_manyring.csv:2-3`; `docs/topology.md:285-287` | doc |
| Bottom H CS | 25 (0,1,4,5,10,11) or 24 (2,3,6–9) | `docs/noc_setup.md:202-203`; writer `gen_config.py:17` `H_CS` | doc |
| Bottom V CS | 37 (12,13) / 33 (14–25) / 38 (26,27) | `docs/noc_setup.md:204-206`; writer `gen_config.py:18` `V_CS` | doc |
| Bottom topology | FullRing | `gen_config.py:514`; `docs/topology.md:265,272` | doc |
| Top `routingStrategy*` | **not written** (library default) | `generate_top` manyring lines `gen_config.py:343-347` omit it | code (library default; smoke `summary.json` readback was `1Hop=1`) |
| Bottom `routingStrategy1Hop` | 2 | `docs/bottom_manyring.csv:5` copied by `gen_config.py:453-456` `write_real_bottom_manyring` | doc |
| Bottom `routingStrategy2Hop` | 0 | `docs/bottom_manyring.csv:6` | doc |

## 7. Link latency / weight (cycles, even-sum constraint)

| Parameter | Sim value | In-repo source | Kind |
|---|---|---|---|
| Top link latency | default **2**; `--top-link-latency` overrides (1–3) | Writer `gen_config.py` `generate_top`. Doc `docs/noc_setup.md:103` range **1–3**. `21×1=21` is odd; `even_sum` (`gen_config.py:262-274`) bumps CS20→0 from 1 to 2 because `TRingConfig.cpp:439` asserts even lap. Lat=1 therefore writes twenty 1s + one 2 (sum 22), not twenty-one 1s. | **假设** (default 2 inside 1–3; lat=1 is the deadlock probe) |
| Top link weight | 1, except 0 on CS 9–10, 10–11, 20–0 | `gen_config.py:382-384`; `docs/noc_setup.md:103` names those three weight-0 links | doc (zero-weight CS); other weights **假设** |
| Bottom ring 0 documented links | 3/6, 4/7, 3/6, wrap 3/50 | `gen_config.py:491-501`; `docs/topology.md:274-278` | doc |
| Other bottom H | lat 3, weight 6; weight 50 on CS12–13 and CS24–0 of 25-CS rings | Writer `gen_config.py:502-509`. Doc `docs/noc_setup.md:208` says H latency **2–4**, weight often 6–7, weight 50 on CS12–13 / CS24–0. Constant 3 is not in the doc. | **假设** (3 inside 2–4; weight-50 CS are documented) |
| Bottom V | lat 4, weight 8 | Writer `gen_config.py:510-514`. Doc `docs/noc_setup.md:208` says V latency **1–7**, weight 3–13. Constant 4 is not in the doc. | **假设** |
| Even-sum bump | ±1 on one H/V link if sum odd (`TRingConfig` assert) | `gen_config.py:261-273,46` | inference |
| 3DIO link width | 32 B/cycle | `Mux3dio.h:29` `bytes_per_cycle`; comment `Mux3dio.h:22` cites `docs/topology.md` §4.1 “typically 32B” | doc |
| 3DIO beat cycles | `ceil(64/32)=2` | `Mux3dio.h:53-54` | inference |

## 8. Port TOML buffers / i-tag (written by gen_config)

Values below are what `write_port_tomls` emits (`gen_config.py:130-222`). Bottom
HA / 3DIO / ChangeRing TOMLs are then overwritten from `docs/port_*.toml`
(`gen_config.py:433-450`). AIC/3DIO `itagThreshold` default 64 matches
`docs/topology.md:402` and `docs/noc_setup.md:370`. Sweep arms override via
`--itag-threshold`.

| Port / field | Sim value | Source | Kind |
|---|---|---|---|
| AIC shareBufferDepth req/rsp/snp/dat | 13 / 9 / 13 / 11 | `gen_config.py:138-141`; `docs/noc_setup.md:374-377` | doc |
| AIC outputBufferDepth req/rsp/snp/dat | 9 / 9 / 9 / 14 | `gen_config.py:138-141`; `docs/noc_setup.md:374-377` | doc |
| AIC in/out latency | 0 / 1 | `gen_config.py:136`; `docs/noc_setup.md:370` | doc |
| AIC `itagThreshold` | 64 (ref); 8/16/32 sweep | `gen_config.py:134`; `docs/topology.md:402` | doc |
| AIC `maxSplitNum` req/rsp/snp/dat | 2 / 2 / 2 / 1 | `gen_config.py:138-141`; `docs/noc_setup.md:374-377` | doc |
| COC shareBufferDepth req/rsp/snp/dat | 14 / 14 / 14 / 22 | `gen_config.py:149-152`; `docs/noc_setup.md:381-386` | doc |
| COC outputBufferDepth | 8 (all channels) | `gen_config.py:146`; `docs/noc_setup.md:379` | doc |
| COC in/out latency | 1 / 1 | `gen_config.py:146` | inference (noc_setup 6.1 lists outLatency 1 only at `docs/flowcontrol_setup.md:390`) |
| HA shareBufferDepth | 14 | `gen_config.py:156`; `docs/port_ha.toml:7`; `docs/noc_setup.md:390` | doc (bottom copies `docs/port_ha.toml`) |
| HA inLatency | 2 | `gen_config.py:158`; `docs/port_ha.toml:9`; `docs/noc_setup.md:390` | doc |
| HA outputBufferDepth req/rsp/snp/dat | 10 / 6 / 10 / 12 | `gen_config.py:162-165`; `docs/port_ha.toml:14,19,24,29`; `docs/noc_setup.md:394-397` | doc |
| HA outLatency req/rsp/snp/dat | 1 / 2 / 1 / 2 | `gen_config.py:162-165`; `docs/port_ha.toml:15,20,25,30` | doc |
| 3DIO shareBufferDepth req/rsp/snp/dat | 18 / 14 / 18 / 16 | `gen_config.py:204-207`; `docs/port_3dio.toml:19,24,29,34`; `docs/noc_setup.md:407` | doc |
| 3DIO outputBufferDepth req/rsp/snp/dat | 9 / 9 / 9 / 14 | `gen_config.py:204-207`; `docs/port_3dio.toml:21,26,31,36`; `docs/noc_setup.md:407` | doc |
| 3DIO in/out latency | 2 / 2 | `gen_config.py:200`; `docs/port_3dio.toml:8-9`; `docs/noc_setup.md:407` | doc |
| SLLC l1 swap th high/low | 11 / 9 | `gen_config.py:180`; `docs/noc_setup.md:401` | doc |
| SLLC l2 swap | `l2SwapInOutTh=64`, duration 42 | `gen_config.py:181`; `docs/noc_setup.md:401` | doc |
| SLLC d2d share/output req,snp,dat | share 12/12/18; out 9/9/11 | `gen_config.py:186-188`; `docs/topology.md:351-362` | doc |
| SLLC d2u share/output req/rsp/snp/dat | share 12/12/12/18; out 9/9/9/11 | `gen_config.py:190-193`; `docs/topology.md:377-389` | doc |
| ChangeRing outputBufferDepth | 15 | `gen_config.py:213`; `docs/noc_setup.md:405` | doc |
| ChangeRing out/in latency | 4 / 0 | `gen_config.py:213`; `docs/noc_setup.md:405` | doc |
| ChangeRing l1 swap th high/low | 8 / 6 | `gen_config.py:215`; `docs/noc_setup.md:405` | doc |
| ChangeRing ejectCbusy window | 64 (`ejectCbusyEn true`) | `gen_config.py:217`; `docs/noc_setup.md:405` | doc |
| `reservedChangeRingSlot` top common | false | `gen_config.py:375` | doc (`docs/noc_setup.md` 4.2 style) |
| `reservedChangeRingSlotNum` top/bottom | 2 | `gen_config.py:376,487` | inference |
| `justCcRingSlot` top | true | `gen_config.py:377` | inference |
| `etagReserveCycle` top | 10 | `gen_config.py:378` | inference (not on bottom; `gen_config.py:486-487`) |
| `reservedChangeRingSlot` top Dat | true | `gen_config.py:397` | doc (noc_setup 3.2 leaf tags) |
| Top Dat `sta_leaf_tag_cc_cs` / `cw_cs` | `0 2 4 6 8` / `1 3 5 7 9` | `gen_config.py:401-402` | inference |
| Top Dat `dyn_leaf_tag_*` | en true; window 100; th 80 90 95; num 1 2 3 | `gen_config.py:403-406` | inference |

## 9. Mux / AFIFO (3DIO hop)

| Parameter | Sim value | In-repo source | Kind |
|---|---|---|---|
| rx/tx buffer | 5 | `run_soc.py:226`; `Mux3dio.h:23`; `docs/noc_setup.md:414` | doc |
| pipe | 20 | `run_soc.py:227`; `Mux3dio.h:24`; `docs/noc_setup.md:414` | doc |
| AFIFO latency | 6 | `run_soc.py:230`; `Mux3dio.h:25`; cited `Mux3dio.h:21` Afifo.cfg | doc |
| AFIFO depth | 15 | `run_soc.py:231`; `Mux3dio.h:26` | doc |
| `resource_pool_size` | 2048 **parsed, unused** | `run_soc.py:228`; `Mux3dio.h:27`; `gen_config.py:50` | doc unused |
| `interleave_size` | 512 **parsed, unused** | `run_soc.py:229`; `Mux3dio.h:28` | doc unused |
| Modeled hop delay | `pipe + 2*afifo_latency = 32` | `Mux3dio.h:52` | inference |
| Modeled occupancy | `5+20+15 = 40` | `Mux3dio.h:51` | inference |

## 10. HA service latency (cycles × HA clock)

| Channel | Cycles | Sim ns @ 1.8 GHz | Source | Kind |
|---|---|---|---|---|
| Req | 9 | 5.0 | `Endpoint.h:291`; `docs/hardware_setup.md:174` | doc |
| Rsp | 2 | 1.11 | `Endpoint.h:291`; `docs/hardware_setup.md:175` | doc |
| Snp | 7 | 3.89 | `Endpoint.h:291`; `docs/hardware_setup.md:172` | doc |
| Dat | 2 | 1.11 | `Endpoint.h:291`; `docs/hardware_setup.md:173` | doc |

## 11. Source-side flow control (srcfc arm)

Written only when `--flow-control on`. Table from `gen_config.py:23-31` /
`docs/flowcontrol_setup.md:297-304` §6.1. Applied to **top Req rings 0/1 only**
(`gen_config.py:393`, `575-581`). Bottom stays `flowCtrl_En false`
(`gen_config.py:487`). Global FCU stays off (`docs/flowcontrol_setup.md:462`).

| Parameter | Sim value | Source | Kind |
|---|---|---|---|
| `flowCtrl_En` | false (`none`) / true (`srcfc` top Req) | `gen_config.py:240,379,393` | doc |
| `flowCtrl_Static_Rate` | 72 | `gen_config.py:24`; `docs/flowcontrol_setup.md:298` | doc |
| `flowCtrl_Credit` | 4 | `gen_config.py:25`; `docs/flowcontrol_setup.md:299` | doc |
| `flowCtrlWindow` | 64 | `gen_config.py:26`; `docs/flowcontrol_setup.md:302` | doc |
| `flowCtrlTimeoutLine` | 128 | `gen_config.py:27`; `docs/flowcontrol_setup.md:303` | doc |
| `flowCtrlSpreadCnt` | 8 | `gen_config.py:28`; `docs/flowcontrol_setup.md:304` | doc |
| `flowCtrlLevel` | 8 16 24 32 40 48 56 | `gen_config.py:29`; `docs/flowcontrol_setup.md:301` | doc |
| `flowCtrl_Static_CS` | `0x55555 0` | `gen_config.py:30`; `docs/flowcontrol_setup.md:300` | doc |

`experiment_srcfc` (`EXP_FC` `gen_config.py:226-234`: rate 112, credit 2, …) is
**not** the P-0198 `srcfc` arm and has **no in-repo hardware table** — **假设**.

## 12. U-turn / i-tag (comparison arms)

| Parameter | Sim value | Source | Kind |
|---|---|---|---|
| i-tag threshold reference | 64 | `gen_config.py:134,198`; `docs/topology.md:402` | doc |
| i-tag sweep | 8 / 16 / 32 / **16 picked for `lib_all_on`** | `--itag-threshold` (`gen_config.py:553`; `run_soc.py:213,309`) | code (same library field). Class-mean makespan lowest at 16 (deterministic; not a seed CI). |
| UturnConnect | unused CS only | `gen_config.py:327` `uturn_connect_line`; top free CS 9,10,20 (`gen_config.py:386-391`) | inference (`H-UTURN-UNUSED-CS`; library `TCsHighWay` U-turn CS must not host a device) |
| Top Dat leaf-tag (default) | on (`sta` CS 0/2/4/6/8 + 1/3/5/7/9, `dyn_leaf_tag_en true`) | `gen_config.py:399-407`; `docs/noc_setup.md:115` | doc |
| Top Dat leaf-tag off | omit sta lists; `dyn_leaf_tag_en false` | `gen_config.py:409`; `run_soc.py:313` `--leaf-tag off` | code (library default `src/TRingConfig.cpp:481-487`) |
| `experiment_srcfc` table | rate 112, credit 2, window 16, timeout 64, spread 3, CS `0x1fffff 0` on top Req **and Dat** | `gen_config.py:226-234,410-411`; `--fc-profile experiment_srcfc`. **No docs/ table.** | **假设** (not the hardware §6.1 `srcfc` arm at `docs/flowcontrol_setup.md:297-304`) |
| `sub_rr` default | **off** → `pick_sub` always sub 0 | `Endpoint.h:72,193-196`; `soc.cpp:39` kSubs 1/2/1/2 | code. Dat1 and Rsp1 idle. Same at `89f9c88`. See `PLATFORM_FACTS.md`. |
| UturnConnect default | **off** | `gen_config.py:555` `--uturn-connect` store_true; `run_soc.py:311` | code |
| Device `insertAfterRemoval` | true (default) / false (`iar_false`) | `gen_config.py:130-199` `write_port_tomls`; `--insert-after-removal` (`gen_config.py:559`; `run_soc.py:315`) | doc default (`docs/noc_setup.md:370`). SLLC/ChangeRing stay true (`src/TPortConfig.cpp:61`) |
| `lib_all_on` | sub-rr + experiment_srcfc + itag 16 + leaf on + iar false | `configs/baseline_lib_all_on.json` | code (future-card baseline; zero-code combo) |

## 13. Bit widths the harness relies on (locked library)

These are ChiRingFabric types; this PR does not edit them. Listed because the
sim uses them.

| Parameter | Sim value | Source | Kind |
|---|---|---|---|
| `m_tgtCs` / `m_tgtport` | `uint64_t` → CS_NUM ≤ 64 | `src/TRingConfig.cpp:77` (locked) | code (library assert) |
| Port ID | 32-bit `die<<16\|port` | `TDaw.h++:3` | doc |
| CHI txn id | `uint32_t flit_txnid` | `tests/esl_wrapper/compat/chi_common.h:95` | code (adapter) |
| Snp / Dat flit bit-width | **not expressed** | no field. Ring model: one flit occupies one slot; channels are slot-homogeneous. CRRF “Snp slot ≥ Dat beat” cannot be stated. | **推断 / 不签** |
| Baseline Snp traffic | **0** | every smoke `summary.json` `traffic.snp=0`; `try_send_snp` is 3DIO forward only (`Mux3dio.h:145,149`). This round’s knobs (srcfc / itag / issue-order / uturn / dat_mcast / leaf / sub_rr / iar) do not inject or route a Snp workload. | code |

## 14. Not modeled (explicit)

| Item | Status | Source |
|---|---|---|
| HBM DRAM timing | 0 extra delay（**推断**，无文档） | `gen_config.py:49` |
| L2 / weight cache | absent | `workloads/p0198-llm-noc/README.md` Scope |
| Bottom 128 B flit | ignored; 64 B used | `gen_config.py:618` |
| `resource_pool_size` / `interleave_size` | parsed, unused | `Mux3dio.h:27-28` |
| Bottom-to-bottom D2D | not wired | `gen_config.py:48` |
| `Core_num=24` | not the rank count | `gen_config.py:44,616` |
| NixBar `xbar_share_buf_depth` | documented, not written by `gen_config.py` | `docs/noc_setup.md:410-411` |

## 15. One-lap ring time (sum of segment link latencies)

Computed as the sum of the latency field of every `Link CS i 1 CS j 0 LAT WT`
line in the generated `Network_parameter{N}.csv`. Writer: `gen_config.py:251-259`
`link_lines`; even-sum bump `gen_config.py:262-274`. Measured files:
`out/p0198_liball/kv_decode_lib_all_on/config/parameter_AI_{top,bottom}/ring_cfg/Network_parameter{N}.csv`
(CSV copy: `workloads/p0198-llm-noc/tables/one_lap_times.csv`).

Director expected: top 42, bottom H ~72–76, V 132/148/152. **Computed values
match those expectations. No discrepancy.** 25-CS H rings are 76 (not 75)
because `25×3=75` is odd and `even_sum` adds 1 (`TRingConfig` even-sum assert).
Ring 0 is already even (documented 3+4+3+…+3 = 76) so it is not bumped.

| Ring | CS | Lap (cycles) | How | Source | Kind |
|---|---:|---:|---|---|---|
| Top 0, 1 | 21 | **42** | `21 × 2` | `gen_config.py:19` `TOP_CS`; `:381` `lats = [2]*TOP_CS`; `:389` `link_lines` | inference (matches director 42) |
| Bottom H 2,3,6,7,8,9 | 24 | **72** | `24 × 3` | `gen_config.py:17` `H_CS`; `:502-509` | inference (in 72–76) |
| Bottom H 1,4,5,10,11 | 25 | **76** | `25 × 3 = 75` + even-sum +1 | `gen_config.py:17,262-273,502-509` | inference (in 72–76) |
| Bottom H 0 | 25 | **76** | documented 3+4+3+… wrap 3 (`3+4+3×23`) | `gen_config.py:491-501`; `docs/topology.md:274-278` | doc |
| Bottom V 14–25 | 33 | **132** | `33 × 4` | `gen_config.py:18` `V_CS`; `:510-514` | inference (matches 132) |
| Bottom V 12, 13 | 37 | **148** | `37 × 4` | `gen_config.py:18,510-514` | inference (matches 148) |
| Bottom V 26, 27 | 38 | **152** | `38 × 4` | `gen_config.py:18,510-514` | inference (matches 152) |

No discrepancy with the director’s expected set.

When `--top-link-latency 1`, top lap is **22** (twenty hops at 1 + CS20→0 bumped to 2), not 21. That is the even-latency assert workaround, not a documented 1-cycle ring.

## 16. Collectives (option A; TrafficGen only)

No AIC↔AIC P2P. Every collective is HA-mediated write/read. See `COLLECTIVES.md`.

| Parameter | Sim value | Source | Kind |
|---|---|---|---|
| Ring AllReduce | RS then AG, `4(N−1)` global phases | `TrafficGen.h` `ring_rs`/`ring_ag`; NCCL ring / Patarasuk & Yuan 2009 | **假设** `H-RING-NEIGHBOR-RANK`, `H-RING-BARRIER-PHASE`, `H-RING-CHUNK-512` |
| Neighbor order | `(rank±1) mod N` program rank, not physical CS | `TrafficGen.h`; `soc.cpp` `program_traffic` | **假设** `H-RING-NEIGHBOR-RANK` |
| Hier AllReduce | 6 phases; die-roots 0 and `N/2` | `TrafficGen.h` `hier_allreduce` | **假设** `H-HIER-DIE-SPLIT` |
| Single-root controls | roots 0 / 5 / 10 (CS 0 / 11 / die2 CS 0) | `generate.py` `OPTION_A_ROOTS`; `aic_map` | **假设** `H-ROOT-SWEEP` |
| Dest-shuffle on ring | HA targets shuffled; plans not | `apply_dest_shuffle(false)` | **假设** (preserve step order) |
| Top lat=1 AR/RS | deadlock (phase 0 write Dat; 309/1920) | `LAT1_DEADLOCK.md`; assert `src/TRingConfig.cpp:439`; unused workaround `TCsHighWay.cpp:1131-1146` | genuine bufferless resource cycle + even-lap bump |
