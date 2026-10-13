# Bufferless Ring NoC: CHI multi-ring NoC model and DV200 SoC simulation platform

[中文](README.ch.md)

This repository contains two things:

1. **The NoC library** (`include/`, `src/`): a cycle-approximate ESL model of a CHI bufferless multi-ring network-on-chip, written in C++ against a SystemC time base. It was built as `libChiRingFabric.so`, the fabric sub-module of a full-SoC performance model. Namespace `totem_v2_chi_ring`, IP name `ChiRingFabric`.
2. **A simulation platform around it** (`tests/`): the original SoC framework (CHI ports, address map, scheduler) is not available, so the platform reconstructs what the library needs and drives it. `tests/soc_sim` simulates the DV200 system (12 top dies stacked on 2 bottom dies). `tests/esl_wrapper` runs single-ring unit cases.

The imported library files are hash-locked (`provenance/esl-2026-09-15.json`). The only changes to `src/` and `include/` are experimental tag policies and cycle-level `*_ua` models. They are off by default, reproduce the original behavior when off, and are tracked in a second manifest (`provenance/esl-2026-09-22-tagext.json`).

Results are outputs of this reconstructed harness, not calibrated silicon numbers.

## Repository layout

| Path | Contents |
|---|---|
| `include/`, `src/` | NoC library: 19 headers (~2.8k lines) and 16 sources (~9.5k lines), plus the original `src/Makefile` |
| `lib/` | Output directory of the original library build |
| `tests/soc_sim/` | DV200 SoC harness: `soc.cpp` / `soc_main.cpp` (dies, endpoints, clock loop), `platform/` (CHI ports, address map, endpoints, traffic, Mux3dio, congestion control), `run_soc.py` (build and run), `gen_config.py` (configuration from the docs), `collapse_batch.py` (batch sweeps), `makespan_report.py` (HTML reports) |
| `tests/esl_wrapper/` | Single-ring unit harness (cases S0 to S5), compatibility headers for the missing framework, dependency bootstrap |
| `docs/` | Hardware and NoC setup documents, the real bottom-die topology and DAW map, the floorplan, the platform deck, FAQ and research notes (see [Documentation](#documentation)) |
| `provenance/` | SHA-256 manifests of the imported files and of the gated patch |
| `artifacts/`, `out/` | Build products and simulation results (git-ignored, regenerated) |

## Quick start

Requirements: Python 3.9+, `clang++` with C++17, and matplotlib for reports (`pip install -r tests/soc_sim/requirements.txt`).

```sh
# 1. Download the pinned public dependencies (Boost, spdlog, toml11) once
python3 tests/esl_wrapper/bootstrap.py

# 2. Baseline: 12 top dies + 2 bottom dies, uniform read, flow control off
python3 tests/soc_sim/run_soc.py --no-sanitize --stages C \
    --op read --top-dies 12 --cycles 600000 --output out/my_read
```

`run_soc.py` checks the source hashes, builds `soc_sim` (clang++, C++17, `-O3` by default), generates the configuration with `gen_config.py`, runs the simulation and writes `out/my_read/report.html`. Per-run outputs are in `<output>/C/`: `summary.json`, `out/events.csv`, `out/group_summary.csv` (per-core first issue and last completion, used for makespan), route and performance CSVs.

Stages: `A` builds one bottom die only, `B` is one top die plus one bottom die, `C` is N top dies (`--top-dies 1..12`) plus their bottom dies.

Useful options:

| Option | Meaning |
|---|---|
| `--op read\|write` | Operation for uniform traffic |
| `--traffic-pattern` | `uniform`, `broadcast`, `gather`, `reduce`, `allgather`, `allreduce`, `alltoall` |
| `--hotspot-frac 0.5 --hotspot-partition 0` | Send half of the requests to HA partition 0 |
| `--open-loop --inject-prob p` | Bernoulli injection for load curves |
| `--flow-control on` | In-ring flow control as documented (top-die Req rings) |
| `--cc-scheme` | Experimental congestion control: `srcfc`, `deficit`, `dbid`, `aimd`, `hat`, `ecn`, `tagwin`, ... (default `none`) |
| `--itag-policy`, `--etag-fc` | Experimental i-tag / e-tag policies (gated `src/` patch) |
| `--die-threads N` | Per-die threads for one long run; output stays bit-identical |

Batch modes (resumable, results and an HTML report in `--output`): `--batch-load-curve`, `--batch-pareto4`, `--batch-collective`, `--batch-collective-collapse`, `--batch-uarch`, `--batch-itag-scope`, `--batch-collapse-calib`.

Pass absolute paths if you call the `soc_sim` binary directly; a relative `--config` path crashes it at startup. `run_soc.py` already does this.

### Visualizer

NoC SimCity replays a run as a 3D city: rings are racetracks, cross-stations are pillars, devices are buildings, and flits move along the lanes. Tracing is off unless you ask for it, and a traced run keeps the same `summary.json` and `events.csv` as an untraced one.

```sh
python3 viz/scripts/make_demos.py --only small_2top
cd viz && npm install && npm run dev
```

`make_demos.py` with no `--only` also builds `uniform_read`, `uniform_write`, `hotspot`, `allreduce` and `flowctl_on` (12 top dies, flits recorded over 0–1500 ns). One run is `run_soc.py --viz --viz-window-ns 0:1500 --viz-txn-stride 32 --viz-name uniform_read`. The site reads `viz/public/traces/<name>.json`. Deploy the production build with `npx wrangler pages deploy viz/dist`.

The layout is not guessed: `tests/soc_sim/viz_layout.py` reads the `data-*` attributes of the two topology drawings (`docs/bottom_die_topology/bottom_die_noc_topology.svg` and `docs/top_die_topology/top_die_noc_topology.svg`, plus their `*_facts.json`) and places every CS, ring path, device, ConnectPoint and TSV where the drawings put them. Each top die is fitted onto its bottom die through its 3DIO links. `viz_export.py` asserts that the simulator topology matches the drawings and fails with a message if not; `--bottom-svg` / `--top-svg` override the drawing paths. After a layout or exporter change, re-pack the existing recordings without simulating: `python3 viz/scripts/make_demos.py --reexport` (add `--only NAME` for one demo). `python3 tests/soc_sim/viz_layout_check.py` prints the per-die CS counts, per-top-die transforms, TSV offsets and ring-path checks.

### Single-ring unit cases

```sh
python3 tests/esl_wrapper/run.py --jobs 4 --initialization explicit   # ASan/UBSan on (default)
python3 tests/esl_wrapper/run.py --jobs 4 --no-sanitize
```

Seven cases on one 4-CS ring: idle, single packets both directions, continuous traffic, credit withholding and recovery, two-source contention, flow control off/on. Every cycle checks packet identity, payload, capacities and credit conservation. See [tests/esl_wrapper/README.en.md](tests/esl_wrapper/README.en.md) and [TEST_PLAN.en.md](tests/esl_wrapper/TEST_PLAN.en.md).

Current status:

| Mode | Result |
|---|---|
| `--no-sanitize` | 7/7 pass |
| sanitizers, `--initialization explicit` | 6/7: S3 (deep back-pressure) hits a null CHI flit access in `TCsHighWay.cpp:535` |
| sanitizers, default raw initialization | 4/7: S3, S4, S5_off also read the uninitialized `m_injectFailByFc` (`TCsHighWay.cpp:666`) |

Both findings are defects of the imported library, kept visible on purpose; the library is not patched to make tests pass.

## Documentation

| Document | Contents |
|---|---|
| [docs/soc_sim_platform.pptx](docs/soc_sim_platform.pptx) | Platform overview deck: positioning, topology, layers, glossary, highway microarchitecture, simulation flow, read/write life cycle, features, benchmarks, how to write your own harness |
| [docs/noc_simulator_faq.html](docs/noc_simulator_faq.html) | FAQ: what a highway is, static/dynamic leaf tagging and routing, how the simulation runs |
| [docs/uarch_top3.md](docs/uarch_top3.md) | Cycle-level microarchitecture of the top-3 control schemes (Chinese) |
| [docs/srcfc_ca_model/](docs/srcfc_ca_model/) | Source flow-control CA model study, deck and PDF (Chinese) |
| [docs/topology.md](docs/topology.md), [docs/noc_setup.md](docs/noc_setup.md), [docs/hardware_setup.md](docs/hardware_setup.md), [docs/flowcontrol_setup.md](docs/flowcontrol_setup.md) | DV200 topology, NoC, hardware and flow-control setup; source of the generated configuration |
| [docs/bottom_manyring.csv](docs/bottom_manyring.csv), [docs/bottom_daw.cfg](docs/bottom_daw.cfg), `docs/port*.toml` | Real bottom-die topology, address window / 3DIO map and port settings |
| [docs/dv200-overall-floorplan.svg](docs/dv200-overall-floorplan.svg) | DV200 floorplan concept (schematic) |

## Baseline results

12 top dies, 2 bottom dies, 512 B requests, hardware outstanding limits (AIC read 512, write 256), flow control off:

| Scenario | Result |
|---|---|
| Uniform read makespan | 4403.2 ns, 46080/46080 transactions |
| Uniform write makespan | 4834.6 ns, 46080/46080 transactions |
| Read load curve | peak 5761 B/ns at 5767 B/ns offered, then collapses to 2.8 to 3.4 TB/s |
| Write load curve | plateau about 5.5 TB/s, no collapse |

All reports are regenerated under `out/` by the batch modes above.

## Scope and assumptions

- The CHI port timing (one-cycle staged visibility), the harness step order, and the AIC/HA/Mux3dio device models are reconstructed from call sites; the original framework was not available for comparison.
- Bottom-die link latencies are mid-points of documented ranges; the real per-ring parameter files are not in the repository.
- Top 3DIO ports 0x50 to 0x57 are forced to device type 3DIO in the harness, because the library's `devTypeByPort` classifies every top port below 0x80 as COC.
- `sllc_link_connect` (bottom-to-bottom D2D) is parsed but not modeled. Cache coherence, HBM timing and power are out of scope.

## Building the library on its own

```sh
cd src
make            # -> ../lib/libChiRingFabric.so
make static     # -> ../lib/libChiRingFabric.a
```

The original `src/Makefile` expects a larger SoC source tree (`SOC_PATH := ../../../`) with SystemC 2.3.1, Boost 1.60, spdlog, toml11 and sibling IPs (`chi_interface`, `Utility`, `PMU`, `ParSim`, ...). It does not build standalone. The platform instead compiles `src/*.cpp` directly with compatibility headers from `tests/esl_wrapper/compat/` and `tests/soc_sim/platform/`.

# NoC library architecture

## Key features

| Feature | Description |
|---|---|
| **Bufferless ring** | No flit queues on the ring. Each direction has one slot per cycle (`m_sendFlit`). A passing flit owns the slot; local injection only takes empty slots |
| **Bidirectional ring** | Every node has two independent highways: CC (counter-clockwise / left) and CW (clockwise / right) |
| **Independent channels** | Req / Rsp / Snp / Dat each instantiate a complete ring with no shared resources; channels can be split further into sub-channels |
| **Multi-ring** | Rings are joined by pairs of RBRG (ring bridge) NIs, forming an H-ring / V-ring grid |
| **Two-phase evaluation** | `work()` does combinational logic and arbitration, `xfer()` moves registers, so update order within a cycle does not matter |
| **Starvation avoidance** | i-tag, e-tag, leaf-tag, change-ring reserved slots, U-turn, L1/L2 swap, in-ring flow control |
| **Configuration driven** | Topology (CSV style) plus port policies (TOML); topology and arbitration change without code changes |

## Object hierarchy

```mermaid
graph TD
    MR["TMultiRing<br/><i>top: multi-ring container + global route table</i>"]

    MR --> RING["TRing x ringCnt<br/><i>one physical ring</i>"]
    MR --> MBR["m_manyBridgeList<br/>1x2 same-die bridge"]
    MR --> SBR["TSchedulerBridge<br/>1x2 cross-die bridge"]

    RING --> NET["TNetwork x channel x subChannel<br/><i>single-channel ring instance</i>"]
    RING --> BR1["m_bridgeList<br/>1x1 bridge"]

    NET --> RCFG["TRingConfig<br/>topology / link latency / reserved slots"]
    NET --> CS["TCrossStation x nodeNum<br/><i>ring node</i>"]

    RCFG --> CCFG["TCsConfig x nodeNum<br/>route table / direction / U-turn"]

    CS --> HW["TCsHighWay<br/><i>CC/CW datapath</i>"]
    CS --> NI["m_niList[UP, DOWN]<br/>up to 2 local NIs"]

    NI --> NID["TNetworkInterface<br/>device side"]
    NI --> NIR["TNetworkInterfaceRbrg<br/>ring-bridge side"]

    NID --> PCFG["TPortConfig<br/>buffers / routing policy / swap"]
    NIR --> PEER["m_rbrgNi <-> twin RBRG NI on the other ring"]

    SBR --> BRX["TBridge"]
    MBR --> BRX
    BR1 --> BRX
    BRX --> NIM["NIs[niPort][channel][sub]<br/>-> TNetworkInterface"]
    NIM -.-> NID
```

**A channel is not a flit field but a separate object tree.** `m_networkList[Req][0]` and `m_networkList[Dat][0]` are two complete, independent sets of CrossStation + Highway + NI. Only `TBridge` joins them at one CHI device port.

A device placement (`ConnectDev`) gives one (ring, CS, UP/DOWN) position per channel for a **1x1** device (one NI set, ticked by its ring), or two positions per channel for a **1x2** device on two rings (two NI sets behind one bridge, which picks per flit the NI where the route starts). 1x2 bridges are in `m_manyBridgeList` or, when cross-die, `m_schedulerBridgeList`, and the caller must tick them.

## Datapath of one node

```mermaid
graph LR
    LCS["left CS<br/>highway"]
    RCS["right CS<br/>highway"]

    subgraph HWB["TCsHighWay (this node)"]
        BUFCC["m_highWayBuf[CC]<br/>delay line, cap = inLat+1"]
        SLOTCC(("m_sendFlit[CC]<br/>single slot"))
        SLOTCW(("m_sendFlit[CW]<br/>single slot"))
        BUFCW["m_highWayBuf[CW]<br/>delay line"]
    end

    NIU["NI - UP"]
    NIDN["NI - DOWN"]
    BRG["TBridge"]
    DEV["CHI device<br/>CPU / HA / SLLC / 3DIO ..."]

    LCS -->|storeFlit CC| BUFCC
    BUFCC -->|"getFlit: ready_time <= now"| SLOTCC
    SLOTCC -->|xfer_phase| RCS
    RCS -->|storeFlit CW| BUFCW
    BUFCW -->|getFlit| SLOTCW
    SLOTCW -->|xfer_phase| LCS

    SLOTCC -.->|"eject: tryWayToLocal"| NIU
    NIU -.->|"inject: tryLocalToWay"| SLOTCC
    SLOTCW -.->|eject| NIDN
    NIDN -.->|inject| SLOTCW

    NIU <--> BRG
    NIDN <--> BRG
    BRG <--> DEV
```

**Link latency.** The sender's `work_phase` stamps `ready_time = now + m_outLatency[dir]`; `xfer_phase` pushes the flit into the neighbor's `m_highWayBuf[dir]`; the receiver's `getFlit()` pops only when `front()->ready_time <= now`. Latency is expressed entirely by `ready_time`; the circular buffer capacity `inLatency+1` is only the in-flight window. Inbound and outbound latencies cross (`ccIn = cwOut`) because they model one bidirectional physical link.

## Phases of one cycle

```mermaid
sequenceDiagram
    participant K as SoC kernel
    participant R as TRing
    participant N as TNetwork
    participant C as TCrossStation
    participant I as NI
    participant H as TCsHighWay
    participant B as TBridge

    Note over K: ===== work(): logic and arbitration =====
    K->>R: work()
    R->>N: work()  (advances ring time only)
    R->>C: work()
    C->>I: pre_work()  <- absorb last cycle's xfer buffers/credits
    C->>H: work_phase()
    Note right of H: arbitration()<br/>getFlit / isTgtCs<br/>updateMergeInfo / setCandidate<br/>tryWayToLocal / tryItag / tryLocalToWay<br/>arbitrationFc / mark_lvl2_swap / updateLeafTagStatus<br/>stamp ready_time
    C->>I: work()
    Note right of I: updateSwapState / updateInputCredit<br/>tryClearEtag / workFc / statistics
    R->>B: work()
    Note right of B: storeFlitFromOutside<br/>sendCredit / sendFlitOutFromNI

    Note over K: ===== xfer(): register moves =====
    K->>R: xfer()
    R->>N: xfer()  (periodic print_perf_log)
    R->>C: xfer()
    C->>H: xfer_phase()
    Note right of H: m_sendFlit -> neighbor m_highWayBuf
    C->>I: xfer()
    Note right of I: RBRG: move to twin NI on the other ring<br/>device NI: xferFc
    R->>B: xfer()
    Note right of B: preXfer: pick_NI_to_insert<br/>pushFlitToIn / updateCredit<br/>getFlitFromNI<br/>xfer_phase: sample device credit
```

`pre_work()` exists because `TCsHighWay::work_phase()` must see the inbound buffers and merge counters **written by the previous xfer**. The order is therefore fixed as `NI.pre_work -> Highway.work_phase -> NI.work`.

Every component self-clocks: it runs `while (ringTime < *m_pSocTime) { ringTime += period; one NoC cycle }`. Dies with different NoC clocks can therefore share one driver loop. The DV200 harness advances global time in 0.2 ns steps.

## Life of a flit

```mermaid
graph TD
    A["CHI device sends a Req/Rsp/Snp/Dat flit"] --> B["TBridge::storeFlitFromOutside<br/>new NetworkFlit(chiFlit)"]
    B --> C["initializeRoutingInfo<br/>m_routerMap[ch][src][tgt] -> TRouter*<br/>off-die target: getPaPort picks the die exit"]
    C --> D["TBridge::preXfer -> pick_NI_to_insert<br/>1x2: choose NI by dual-ring credit / RR / adapt"]
    D --> E["TNetworkInterface::pushFlitToIn<br/>assign flit ID, set outport_id<br/>compute m_tgtCs / m_tgtAllCs / m_tgtport for this ring"]
    E --> F["input buffers: share pool -> split FIFO -> input head"]
    F --> G{"highway slot empty?<br/>or reserved / i-tag / leaf-tag slot usable?"}
    G -->|no| H["injection fails<br/>count failures -> may set i-tag / trigger swap / send flow control"]
    H --> G
    G -->|yes| I["injected: owns m_sendFlit[dir]"]
    I --> J["travels hop by hop<br/>ready_time += outLatency per hop"]
    J --> K{"isTgtCs:<br/>this CS in m_tgtCs?"}
    K -->|no| J
    K -->|yes| L{"canSendFlitToLocal<br/>room in target NI output?"}
    L -->|no| M["eject fails<br/>e-tag reserves a slot / set can_uturn<br/>keep looping (looped_times++)"]
    M --> J
    L -->|yes| N{"target NI type"}
    N -->|device NI| O["m_outputBufList<br/>-> TBridge::getFlitFromNI<br/>-> sendFlitOutFromNI -> CHI device"]
    N -->|RBRG NI| P["pushFlitToOut: routerLevel++<br/>recompute tgtCs / direction for the next ring"]
    P --> Q["RBRG::xfer: twin has credit<br/>-> reInitializeNetworkFlit<br/>-> twin pushFlitToInBuffer"]
    Q --> F
```

**Credits.** A device's TX credit starts at 0. Every NoC cycle the bridge grants one more credit per channel and sub-channel while granted-but-unused credits are below the NI's free slots (the minimum over both NIs for a 1x2 bridge). The device is therefore refilled within a few cycles; throughput is lost only when the NI itself is full.

## Module responsibilities

| Class | Lines (h+cpp) | Responsibility |
|---|---|---|
| `TMultiRing` | 163 + 1756 | Top level. Reads the multi-ring configuration, builds rings and RBRG pairs, Floyd distances between rings, global route table, `connectDevice` for CHI devices, runtime target-CS masks, multicast/DMT target pruning |
| `TRing` | 58 + 102 | One physical ring. Owns `TNetwork[channel][sub]`, ticks networks, nodes and 1x1 bridges in order |
| `TNetwork` | 73 + 377 | Single-channel ring instance. `constructRing()` builds and links nodes (HalfRing / FullRing), places change-ring reserved slots and static leaf-tag slots, performance logs |
| `TCrossStation` | 85 + 485 | Node. Orders `pre_work -> highway.work_phase -> NI.work`, `calOutputDirection`, `createNi` / `createRbrgNi` / `initRbrgSlot`, counter snapshots |
| `TCsHighWay` | 180 + 1470 | **Ring datapath.** Two-direction slot arbitration, eject/inject, i-tag / leaf-tag / reserved slots / U-turn / L2 swap marking, flow-control packet forwarding, busy and failure statistics |
| `TNetworkInterfaceBase` | 367 + 1256 | NI base. Three-level input buffers + credits, output merge, e-tag, L1/L2 swap state machines, token-bucket flow control, cbusy, statistics |
| `TNetworkInterface` | 69 + 785 | Device NI. **Direction choice and all routing policies** (shortest / adaptive / ratio-WRR / HA / SLLC / UB dynamic / busy-direction / highway redirect), DAT multicast split, DMT target optimization |
| `TNetworkInterfaceRbrg` | 59 + 386 | Ring-bridge NI. Paired with a twin on another ring; `pushFlitToIn` is disabled (flits only arrive by ejecting from the highway); `reInitializeNetworkFlit` resets per-ring state; index-pool output merge |
| `TNetworkInterfaceXbar` | 185 + 910 | SLLC-side CHI pipe / crossbar. PIPE 1:1; CROSSBAR private + shared buffers with target arbitration; inter-SLLC low-power Tx/Rx gating and drain detection |
| `TBridge` | 105 + 747 | CHI device adapter. CHI flit <-> NetworkFlit, routing initialization, NI selection, credit protocol, device/ring frequency ratio (`m_freqDivision`) |
| `TSchedulerBridge` | 41 + 54 | Unified tick for 1x2 / cross-die bridges that belong to no single `TRing` (`m_token` unused) |
| `TReserveState` | 50 + 122 | e-tag state machine: tag / check / grant / clear |
| `TRingConfig` | 120 + 489 | Ring configuration parsing + `generateCsConfig()` (Floyd shortest paths inside the ring, per-CS route tables and loop periods) |
| `TCsConfig` | 83 + 103 | Derived per-CS configuration (route table, link latency, loop direction, U-turn); not file driven |
| `TPortConfig` | 177 + 309 | Per-port TOML: `[common]` defaults, `[req]/[rsp]/[snp]/[dat]` overrides |

Line counts are of the original imported files.

## Key mechanisms

### Injection / ejection arbitration on a bufferless ring

`TCsHighWay::arbitration()` is not one round-robin arbiter but a **structured priority**:

1. **U-turn node** (`m_isUturn`): only `tryUTurn()`, then return; no eject, no inject, no tagging.
2. **`m_canInsertAfterRemove || m_directConnect`**: eject first, then inject. A successful eject clears `m_sendFlit`, so local injection can fill the hole in the same cycle.
3. **Default**: inject first, then eject. Injection sees the original occupant; even if an eject frees the slot afterwards, it is not reused in this cycle.

The two local ports (UP / DOWN) are round-robined with `m_localInputTokenList[dir]`: the last winner tries last.

**"Ring traffic always wins."** When `m_sendFlit[dir]` holds a `valid` flit, local injection cannot overwrite it. The only ways into a non-empty slot all require an occupant with `valid == false` (a placeholder):

| Path | Condition |
|---|---|
| L1 swap takeover | NI is in `m_l1SwapState` and the occupant is invalid |
| `tryRbrgSlotProcess` | Occupant is an unused change-ring reserved slot and `canUseResvervedSlot` matches device type / zone / CS ID / ring ID |
| `tryLeafTagProcess` | Occupant is an invalid dynamic leaf-tag slot and the injecting device is COC |

### Starvation-avoidance mechanisms

| Mechanism | Protects | How | State |
|---|---|---|---|
| **i-tag** | injection starvation | After `itagThreshold x 2` cycles of failed injection, marks a **passing flit** `sender_tagged`. After one revolution it ejects and becomes a placeholder; back at this CS, `tryItagProcess` lets the waiter take it | `NetworkFlit` flag + one `m_haveItag` per highway |
| **e-tag** | ejection starvation | When the target NI output is full, the ring flit reserves an output slot with `tryToTag`; the NI grants it on `popFlitFromOut` and locks it `m_etagReserveCycle` cycles before the flit is expected back | `TReserveState` per NI |
| **Static leaf-tag** | injection by one device class | Placeholder flits placed at build time on listed CSs; only COC (AI top die) / SLLC_D2U (IO die) may use them | `is_sta_leaf_tagged` + `changeRingCanUseFlagList` |
| **Dynamic leaf-tag** | injection starvation (adaptive) | Every CS on a ring with dynamic tagging enabled tracks its injection-failure rate over a sliding window; levels with hysteresis (`m_dyn_leaf_tag_th[]`) set how many passing slots it tags. Only COC may inject into a tagged empty slot | `m_input_fail_cycle_list` + level machine |
| **Change-ring reserved slot** | ring-change / privileged injection | Placeholder flits placed at build time, restricted to device types (RBRG / CPU / 3DIO), target zone, CS ID or target ring ID | `changeRingReserved*` fields |
| **U-turn** | flits stuck after eject failure | A U-turn node swaps CC/CW slot contents when both directions allow it, at most 3 times | `can_uturn` / `uturn_times` |
| **L1 swap** | injection starvation / output back-pressure | NI forced to one direction, "one in, one out": injects only when that direction has a local-bound flit; may inject in the wrong direction and go the long way | `m_l1SwapState` |
| **L2 swap** | long-term congestion | Marks in-flight flits `m_secSwapFlag` and ORs in extra target CSs toward the swap main ring, so traffic drains through other rings | `m_l2SwapState` + `mark_lvl2_swap` |
| **In-ring flow control** | global congestion | NI maps its injection-failure rate to `m_fcValue`, broadcasts it in a `NetworkFlowCtrl` along the ring (`m_fcSpreadCnt` hop budget); receivers throttle injection with a token bucket | `m_flowCtrlTable` + `m_tokenBucketFc` |

Leaf tags, i-tags and e-tags only decide which empty slot an NI may use; they never change a flit's path. Lost slots still change performance.

### NI input buffers (three levels)

```mermaid
graph LR
    DEV["TBridge<br/>pushFlitToIn"] --> SH["share buffer<br/><i>shared pool</i><br/>m_shareBuffer[]<br/>+ free index list<br/>+ per-direction used index queues"]
    SH --> SP["split buffer<br/><i>per-direction FIFO</i><br/>m_splitBuffer[CC/CW]"]
    SP --> HD["input head<br/><i>1-cycle inject register</i><br/>m_inputHead[CC/CW]"]
    HD --> ARB["candidateArb<br/>-> peek/popCandidate"]
    ARB --> HWY["TCsHighWay"]
```

Four shapes follow from `m_shareBufferEn` / `m_singleSplitEn` / `m_doubleSplitEn` (single and double split are exclusive): share-only goes share -> head; double-split + share uses all three levels; head-only goes straight to head. A share slot's index can sit on both the CC and CW used queues (`m_broadcastSplitEn`): one storage entry, two logical directions. In the DV200 baseline, device and 3DIO ports are share-only and change-ring ports are head-only.

Credit return is delayed (`m_crdReadyTime`, default 2 cycles), modeled with `m_crdRdyTimeForShare/Split`. `TBridge` advertises the **minimum** credit of all attached NIs.

`candidateArb` direction priority: only one side valid (may be redirected by `m_inputHighwayRedirectEn`) > i-tag hit > forced by L1 swap > idle highway > higher occupancy (biased by `m_busyDirectionEn`) > opposite of last direction.

### Output merge

Both highways eject into one NI output FIFO. `updateMerge()` derives `m_isOutFull` and `m_mergeRR` from **last cycle's** in/out counts; `noReservedBuf(dir) = m_isOutFull || (m_mergeRR && dir != m_rrMergeDirection)`, so the two directions never grab the last slots in the same cycle. When `noReservedBuf` is true, a ring flit can only take the e-tag path.

## Routing

### Three levels of addressing

```mermaid
graph TD
    P["CHI portId<br/><i>catDiePortId(die, port)</i>"] --> R["TRouter<br/>m_routerPath[path][hop] = TRouterNode(ring, cs, port, direction)<br/>m_priDist / m_secDist / m_selectId / m_vringDetourIdx"]
    R --> M["uint64_t CS bit masks<br/>m_tgtCs      preferred eject CS on this ring<br/>m_tgtAllCs   all acceptable CSs on this ring<br/>m_tgtport    UP(0) or DOWN(1) at that CS"]
    M --> D["per-CS route table<br/>TCsConfig::m_routeTableMap[tgtCs] -> output port"]
```

`m_tgtCs` and friends are `uint64_t` bit masks indexed by CS id, so **`CS_NUM <= 64` (asserted in code)**. When `isTgtCs()` hits the preferred CS, it sets `m_tgtCs = m_tgtAllCs`, unlocking all equivalent targets as legal eject points.

### A "hop" is a ring change

| Type | Case | Path nodes |
|---|---|---|
| **0-hop** | same ring | `[src, tgt]` |
| **1-hop** | H ring <-> V ring through one RBRG | `[src, conSrc, conDst, tgt]` |
| **2-hop** | V -> H -> V | `[src, V-RBRG, H in, H out, V-RBRG, tgt]`, limited to device pairs (HA / D2D / D2U / 3DIO / STARS / SDMAM) |
| **V-ring detour** | adjacent V-ring groups, avoiding a bottleneck | 6-node detour path, recorded in `m_vringDetourIdx` |

`m_routingStrategy1Hop` (0 to 4) selects whether 1-hop routes are ranked by source ring, destination ring, total, H hops or V hops; `m_routingStrategy2Hop` (0 to 1) likewise. `SpecialRoute` / `SpecialPRBSRoute` override any entry of `m_routerMap`. `mrgSameGrpRte()` merges the routes of equivalent ports in a `portIdGroup` ("any of them").

Distances between rings use `MultiFloyedShortestPath` in `common.h` (keeps all equal first hops), with edge weights 1 for the same ring and 2 per `ConnectPoint`.

### Routing decision points

| When | Code | Decision |
|---|---|---|
| Build | `TMultiRing::createRouter`, `generate0/1/2HopRouter` | Candidate paths per channel and (src port, dst port) |
| Flit enters the NoC | `TBridge::initializeRoutingInfo` | Off-die target -> local exit port (`getPaPort`); pick a path |
| Flit enters a ring | `TNetworkInterface::pushFlitToIn`, `TNetworkInterfaceRbrg::pushFlitToOut` | CC/CW and target-CS mask for this ring |
| Every CS | `TCsHighWay::isTgtCs` | Only "eject here?"; highways never choose a path |

### NI routing policies

Priority (non-adaptive branch): **ratio-WRR > HA special routing > SLLC special routing > UB dynamic routing > shortest path**.

| Policy | Trigger | Behavior |
|---|---|---|
| ratio routing | TOML `[[channel.ratioRouting]]` matches src/tgt | 2-way WRR between the shortest and the opposite direction |
| HA special routing | `m_ha_special_routing` and target is SLLC | hard-coded 1:2 RR (shortest : opposite) |
| SLLC special routing | `m_sllc_special_routing` and target HA in a hard-coded ID list | same 1:2 RR |
| UB dynamic routing | sliding-window injection failures > `m_ubDynRoutingFailTh` | force the opposite direction |
| adaptive | `m_adaptRouteFlag` | recompute targets on this ring; with double split, re-pick the buffer direction by occupancy / credit |
| dual-ring (in `TBridge`) | device on two NIs | switch when the preferred NI's credit <= `LowCrd` and the other >= `HighCrd`; RR when equal |
| DMT target swap | DAT DMT broadcast on SLLC_D2D | put the nearer of two targets first |

## Configuration

Three independent parsers, three formats:

| Level | Format | Parser | Main contents |
|---|---|---|---|
| Multi-ring fabric | custom line tokens | `TMultiRing::readConfigFile` | `ring_cnt` / `Hring_cnt` / `sub_channel_cnt` / `ConnectPoint` (RBRG between rings) / `ConnectDev` (device placement) / `SpecialRoute` / `routingStrategy*Hop` / `portIdGroup` / `swapMainRing` / DMT switches |
| Single-ring topology | CSV style | `TRingConfig::readConfigFile`, 3 overlays | `CS_NUM` / `Node_list` / `Topology` (HalfRing / FullRing) / `Link` / `Special_Routing` / `UturnConnect` / change-ring reserved slots / leaf-tag / flow control |
| Port policy | **TOML** | `TPortConfig::parseToml` | buffer depths and enables, latencies, credits, i-tag threshold, adaptive / dual-ring / busy-direction / UB dynamic routing, L1/L2 swap thresholds, cbusy, `[[wrrD2uWeight]]`, `[[ratioRouting]]` |

Ring configuration is read as `Network_parameter_common.csv` -> `Network_parameter{ringId}.csv` -> `Network_parameter{ringId}.csv_{Req|Rsp|Snp|Dat}`, later files overriding earlier ones. Port TOMLs use `[common]` as the base with per-channel overrides. `TCsConfig` is derived by `TRingConfig::generateCsConfig()`.

At run time the files are read from `ring_cfg/` under `TSocCfg::m_cfgPath`. For DV200, `tests/soc_sim/gen_config.py` generates them from the setup documents and copies the real bottom-die files from `docs/`.

## Observability

- **Performance log** (spdlog logger `RingPerf`): `TNetwork::xfer()` calls `print_perf_log()` every `get_interval("RingPerf") x nocFrequency` cycles and writes per-CS interval and cumulative CSVs: highway occupancy (`cc_out_valid` / `cw_out_valid`), loops after eject failure (`*_loop_cnt`), injection/ejection failures, NI in/out counts, L1/L2 swap cycles, buffer maxima, average latency.
- **Debug log** (`m_debugLogger`): per-flit routing, tag, swap and flow-control decisions, controlled by `RING_DEBUG`.
- **cbusy back-pressure**: `m_ejectCbusyEn` (eject-failure window) and `m_bufCbusyEn` (output-buffer occupancy levels) write a 0 to 3 cbusy value back into CHI DAT/RSP flits.

## Known unfinished parts and dead code

| Location | Status |
|---|---|
| `TCsHighWay::tryDirectToNi` | declared only; direct connect is inlined in `tryLocalToWay` |
| `TCsHighWay::canUTurn` | distance check sits after `return true` and never runs |
| `TNetworkInterfaceBase` flow-control punish ladder | `m_flowCtrlPunish` / `m_flowCtrlCreditRateEnterPunish` never written; the progressive algorithm is commented out. Current policy is binary: congested -> fixed `rateBase`, otherwise 1.0 |
| `m_l1SwapExitByInBuffer` / `m_l1SwapInBufferTh` | parsed, but L1 swap exit condition 3 is hard-coded `true` |
| `m_inputheadBypass` | parsed and checked, never used in the datapath |
| `TNetworkInterface::m_prbs11` | declared, never referenced; ratio-routing randomness comes from a `std::hash`-seeded `TWrrArbitor` |
| `TSchedulerBridge::m_token` | resized, never read or written |
| `TMultiRing::getGoSwapAllRingCs` / `m_sllcOnePortBridgeList` | defined / declared, never called / filled |
| `TReserveState::grantReserveSlot` | remaining time `reservCycle` is `uint32_t` and underflows after a loop timeout |
| `TNetworkInterfaceXbar` PIPE mode | depth 12 and latency 1 hard-coded |
| `include/power_monitor.h` | empty file |
| 2-hop / V-ring detour | H-ring numbers (8/9/11/10), HA groups, SLLC ID lists are product-specific hard-coding |
| `TMultiRing::getNisByPortId` | scans only `m_bridgeList` (1x1), not `m_manyBridgeList` or scheduler bridges |
| `TNetworkInterfaceBase::m_injectFailByFc` | not initialized by the constructor (UBSan at `TCsHighWay.cpp:666`); the harnesses set it explicitly |
| `TCsHighWay.cpp:535` (eject path) | member access through a null CHI flit under deep back-pressure (UBSan, esl case S3) |

## Glossary

| Term | Meaning |
|---|---|
| CS | Cross Station, a ring node (router) |
| Highway | The ring datapath inside a node, CC (counter-clockwise / left) and CW (clockwise / right) |
| NI | Network Interface, a local port of a node, at position UP or DOWN |
| RBRG | Ring Bridge, a pair of ring-bridge NIs joining two rings (not a CHI device, no TBridge) |
| flit | Transfer unit on the ring; `NetworkFlit` wraps one CHI Req/Rsp/Snp/Dat |
| i-tag / e-tag | Injection-side / ejection-side slot reservation marks |
| leaf-tag | Slot reserved for one device class (COC on the AI top die); static (fixed CSs) or dynamic (any CS, by failure rate) |
| swap | Congestion deflection: L1 forces one direction, L2 diverts to the swap main ring |
| H ring / V ring | Horizontal ring (id < `Hring_cnt`) / vertical ring |
| DMT | Direct Memory Transfer: one DAT flit with two targets |
| AIC | AI core on a top die |
| COC | Coalesce buffer on a top die (`topology.md`); `noc_setup.md` calls it a compute cluster |
| HA | Home agent in front of HBM on a bottom die |
| 3DIO / Mux3dio | Vertical port between a top and a bottom die / the harness model of that link |
| SLLC D2D / D2U | System-level cache ports: die-to-die / die-to-up |
| DAW | Die address window: maps an address to an HA partition and to the 3DIO port that reaches it |
| cbusy | CHI congestion feedback (0 to 3) written back by the NoC |
