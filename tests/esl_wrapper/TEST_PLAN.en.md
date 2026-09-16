# External ESL stimulus suite

## Scope and assumptions

The harness constructs the imported `TMultiRing` and connects endpoints through its real `connectDevice()` method. The original routing, NI queues, arbitration, ring links, credit calculation and local flow control execute unchanged. Imported `include/` and `src/` files are never rewritten.

The original CHI/SoC runtime is missing. The finite-capacity CHI adapter and its phase order are explicit test assumptions. Results establish functional behavior in this wrapper; reported cycles are not calibrated full-ESL or DV hardware performance. No fixture value is written to the DV baseline.

The fixture is one same-die four-CS FullRing with NORMAL port IDs 16–19, one subchannel per REQ/RSP/SNP/DAT channel, and REQ-only traffic. It uses split input depth 4 plus a separate one-slot head, output depth 4, NI-to-Bridge depth 1, and external receive capacity 4. Ring links, NI input and NI output each use one cycle; internal credit readiness uses two cycles. Adaptive routing, swaps, special devices and multicast are disabled.

`topology.csv.in` uses the original syntax. The wrapper substitutes only the absolute `ports.toml` path and writes `effective_topology.csv` in the output directory. Paths containing whitespace are rejected because the imported parser cannot handle them reliably. The `base` and `flow_on` common files match byte-for-byte; only the latter adds a REQ-channel `flowCtrl_En 1` override. Local FC uses window 16, timeout 32, spread 4, rate 8/128, token capacity 4, thresholds 1/2/4/8 and all four UP NIs.

## Initialization modes

The default `--initialization raw` preserves original object initialization. The imported constructor does not initialize `m_injectFailByFc`; the congested FC-disabled path reads that bool. Raw mode retains this reproducible defect.

`--initialization explicit` sets **only** `m_injectFailByFc=false` on the 16 NIs after connecting devices and before the first tick. The field records whether an injection failed because of FC; original `xferFc()` already clears it when FC is enabled. This external initial-condition addition changes no source file, but must be identified separately from raw behavior. Results record the mode and exact overridden field, value, instance count and phase. It is not a restoration of the missing calibrated SoC environment.

## Cases

| Case | Stimulus and receiver behavior | Required outcome |
|---|---|---|
| S0 | No traffic, 32 cycles | Synchronized clocks and no business flits |
| S1 | One CS0→CS1 packet and one CS0→CS3 packet | Both arrive; original counters confirm CC and CW injection |
| S2 | 64 CS0→CS2 REQs, one offered each cycle | All arrive with correct IDs, addresses and endpoints |
| S3 | 128 CS0→CS2 REQs; withhold returned sink credits during cycles 48–175 | Source is blocked, no acceptance in settled pause cycles 144–175, delivery resumes after cycle 176 and all packets drain |
| S4 | 128 packets each from CS0 and CS2 to CS1 | Both sources complete within this run’s 6000-cycle budget; no general fairness guarantee |
| S5_off / S5_on | Identical S5.csv: 128 packets each from CS0 and CS3 to CS2; sink consumes once per four cycles | Conservation and drain for each setting; on must receive nonzero local-FC messages and exercise token-bucket blocking, off must show neither; timing has no preassigned improvement direction |

`offer_cycle` is the earliest requested injection. `accepted_cycle` is when an actual credit permits a send. Blocked traffic remains pending at its source.

## Tick and checks

1. Advance the shared SoC clock by exactly one; endpoints inspect previously committed data and credits.
2. Consume according to the selected sink service policy, return at most one credit per channel, and attempt eligible source sends.
3. Execute original `TRing::work()` then `TRing::xfer()`. TRing already schedules attached Bridges; the harness does not schedule them again.
4. Commit all external ports once and validate capacity and exact credit/data reservation conservation.
5. Independently enumerate real NI/head/output, Highway, Bridge and port storage; compare actual live transaction IDs with the accepted/delivered ledger.

Each cycle checks `accepted = delivered + actual live packets`, full ID-set equality, duplicate storage owners/IDs, payload address and endpoint integrity, queue/credit bounds and network/CS clock synchronization. Imported assertions remain enabled. Each packet has a 4096-cycle deadline and each case a 6000-cycle limit. Completion requires an additional 32 consecutive cycles with no business flits.

Additional physical-resource invariants require `split credits + split occupancy + pending returned credits = split depth` and require the original occupancy statistic to equal actual split/head storage. At each committed boundary, Bridge `credits_sent` must equal adapter reservations, equal source available credits plus committed input flits, and be no greater than actual NI credits. The separate head slot does not consume a split credit.

The imported `getInputBufferMaxFlitNum()` returns current occupancy, not capacity. Initial external Bridge receive credits therefore use the NI's initial `getCreditNum()`, and capacity checks use this fixture's declared split depth. FC blocking is observed after work and before xfer clears the original flag; the first tick is excluded because the original constructor leaves that observation flag uninitialized until the first xfer. Traffic starts at cycle 32.

## Outputs and metric definitions

- `result.json`: outcome, packet counts, timing, ring directions, backpressure and FC observations.
- `events.csv`: per-packet acceptance/delivery, offer cycle and actual latency.
- `cycles.csv`: actual in-flight count and cumulative source-credit, original injection-failure and occupancy measurements.
- `stimulus.csv` and `effective_topology.csv`: the inputs used by that run.

Transport latency is measured from accepted send to sink consumption, including external adapter and sink service delays. Offer-to-delivery latency additionally includes waiting at the source; both means and maxima are recorded. Results also record the four-slot endpoint capacity and one-cycle data and credit visibility delays. Source-credit blocking counts each source separately, so two blocked sources in one cycle count twice. NI injection failures are original Highway input-failure counters and differ from source-credit blocking. Input occupancy includes split queues and their separate head; it can exceed the split depth while each queue still respects its own bound.

CHI opcode/coherence semantics, RSP/SNP/DAT traffic, multicast/DMT, multi-die/multi-ring routing, special-device detours, global FCU, power, and real CPU/cache/SRAM service are outside this suite. The REQ opcode is opaque metadata that the imported NoC does not inspect.

## S5 activation condition

With a total sink service rate of 1/4 packet/cycle, each source averages approximately 1/8. The original 32/128 token refill rate and an intermediate 16/128 probe did not exhaust tokens, so the activation assertion correctly failed. The current common fixture uses 8/128. Both on/off runs still use identical topology, stimuli, service policy and all common parameters; only the enable differs. This is a deliberate throttling exercise, not a presumed performance improvement. Those rate probes are historical diagnostics from before migration; their original output directory is not included on this branch. See the [validation record](../../docs/en/tryrun-results.md) for the actual rerun of the current 8/128 fixture.
