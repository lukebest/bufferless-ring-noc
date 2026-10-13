# Top-die link latency = 1: AR/RS deadlock

**Reproduced.** `tp_allreduce` and `tp_reducescatter`, `--top-link-latency 1`,
`aic_down_1x2`, os=512, dest-shuffle seed 20260903, 2 top dies.
Both ran 80000 cycles and did **not** complete (0/1 seed on this probe;
captain: 0/8). Ring model was not edited.

Dump: `out/p0198_lat1_probe/tp_allreduce_none_aic_down_1x2_shuf_os512_r0_lat1`
(RS dump is the same hang in phase 0).

## What is written (even-lap workaround)

`noc_setup.md:103` allows top link latency 1–3. `21 × 1 = 21` is odd.
`TRingConfig.cpp:439` asserts `m_oneCycleLatency % 2 == 0`.
`gen_config.py` `even_sum` therefore bumps CS20→0 from 1 to 2.
Written top ring: twenty hops at 1, one hop at 2, lap **22** (not 21).
Weight 0 on CS20→0 is unchanged (`noc_setup.md:103`).

The ring **constructs**. The even-latency assert does not fire. This is
not a crash; it is a hang.

## Minimal repro

```bash
python3 workloads/p0198-llm-noc/generate.py --smoke --run \
  --class tp_allreduce --baselines none --seeds 20260903 \
  --top-3dio-place aic_down_1x2 --top-link-latency 1 \
  --outstanding 512 --dest-shuffle \
  --output /workspace/out/p0198_lat1_probe
```

Same hang for `tp_reducescatter` (identical phase-0 write-own plan).

## State at hang (who waits on what)

From `C/summary.json` (`hang_cores`, `inflight_txns`, `traffic`):

| Field | AR | RS |
|---|---|---|
| ticks | 80000 | 80000 |
| phase | **0 / 4** | **0 / 2** |
| accepted | 640 | 640 |
| done | **309 / 1920** | **309 / 1280** |
| blocked | 7,032,903 | 7,032,903 |

Phase 0 is write-own: 20 ranks × 32 chunks = 640 writes. **Every rank
issued all 32** (`phase_cursor == plan_this_phase == 32`). All 640 Reqs
were accepted. Only 309 writes completed (Rsp/Dat returned).

Ranks still waiting (inflight and `write_q` Dat beats):
0,1,3,5,6,7,10,13,14,15,16,17,19.
Ranks that finished their 32 writes: 2,4,8,9,11,12,18.

Inflight txns: `accepted > 0`, `rsp_at == 0`, `dat_at == 0` — Req left
the AIC, no HA response. `awaiting_grant == 0` (not DBID).
`write_q > 0` on the stuck ranks: remaining Dat beats cannot inject.

`core_ring_counts.csv` (AIC+3DIO):

| CHI ch | inject_succ | inject_fail |
|---|---:|---:|
| 0 Req | 1280 | 820 |
| 1 Rsp | 309 | 2 |
| 3 Dat | 5052 | **1,046,367** |

Last completion ~497.2 ns ≈ 2486 cycles (`Endpoint.h` `kSimStepNs=0.2`),
then ~77500 cycles with **zero** further completions.

`advance_collective_phase` (`TrafficGen.h`) will not leave phase 0 while
any rank has `inflight` or `write_q`. That is why AR/RS never start the
root-read phase.

## Classification

**Genuine protocol deadlock on a bufferless ring (resource cycle), with a
model constraint that forbids a uniform 21×1 ring.**

Not:

- A TrafficGen plan bug. The same 640-write phase completes at lat=2
  (r2 os=512 AR). All ranks issued; hang is mid-Dat, identical AR vs RS.
- The even-latency **assert** (`TRingConfig.cpp:439`). Construction
  succeeds; lap is 22.
- The one-cycle special-struct workaround
  `TCsHighWay::setSpecialStructLatecny` (`TCsHighWay.cpp:1131-1146`),
  called only from `TNetworkInterfaceBase.cpp:42-43` when
  `doubleSplitEn && maxSplitNum==1`. AIC TOML has `doubleSplitEn=false`
  (`gen_config.py` `write_port_tomls`), so this path is **not** taken.
- srcfc / DBID credit (`awaiting_grant=0`, `--flow-control off`).

Is:

A Dat-ring resource cycle. Bufferless highway = one slot per CS plus a
delay line of size `latency+1` (`TCsHighWay.cpp:70-71`,
`docs/noc_simulator_faq.html`). AIC Dat injects need an empty slot
(`flush_write_data` / `try_send_dat`). Those slots are occupied by Dat
flits that cannot eject (3DIO/HA backpressure; `eject_fail_life=2274`).
HA cannot finish the remaining writes without those beats, so it cannot
return Rsp/Dat and cannot free the path. Static Dat leaf-tag placeholders
(`TNetwork.cpp:166-172`, `sta_leaf_tag_cc_cs 0 2 4 6 8` /
`cw 1 3 5 7 9`) already reserve 5 slots per direction on a **22-slot**
ring (vs 42 at lat=2). After the last successful eject, the ring never
gains a hole. That is a closed resource cycle, not slow congestion.

The even-sum bump (`gen_config.py:262-274`) is a **contributing model
artifact**: you cannot run the documented 1-cycle ring as 21×1 because
`TRingConfig.cpp:439` forbids an odd lap. The hang is what the closest
bootable “lat=1” ring (22-cycle, 20×1+1×2) does under write blast.

## File:line

| Item | Location |
|---|---|
| Even-lap assert | `src/TRingConfig.cpp:439` |
| even_sum bump | `tests/soc_sim/gen_config.py` `even_sum` |
| Unused one-cycle workaround | `src/TCsHighWay.cpp:1131-1146`, `src/TNetworkInterfaceBase.cpp:42-43` |
| Highway buf = latency+1 | `src/TCsHighWay.cpp:70-71` |
| Static leaf tags | `src/TNetwork.cpp:166-172` |
| Who waits (phase barrier) | `tests/soc_sim/platform/TrafficGen.h` `advance_collective_phase` |
| Who waits (Dat beats) | `TrafficGen.h` `flush_write_data` / `try_send_dat` |
| Hang dump | `tests/soc_sim/soc.cpp` `hang_cores` / `inflight_txns` |

No ring-model fix in this turn.
