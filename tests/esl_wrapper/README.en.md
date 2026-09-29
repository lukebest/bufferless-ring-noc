# Run the external ESL tests

Current status: **7/7 pass** with `--no-sanitize`; **6/7** with sanitizers and `--initialization explicit` (S3 hits a null CHI flit access in `TCsHighWay.cpp:535` under deep back-pressure, so the full suite exits nonzero). See the [main README](../../README.md#single-ring-unit-cases).

1. From the repository root, download the pinned public dependencies:

   ```sh
   python3 tests/esl_wrapper/bootstrap.py
   ```

2. Compile the original NoC sources and run the first stimulus batch with recorded initial conditions:

   ```sh
   python3 tests/esl_wrapper/run.py --initialization explicit
   ```

3. Open the final `Evidence` directory and read `summary.json`. A fully passing batch reports `"status": "passed"`.

Budget 10 minutes for the first run, including downloads, and 1 minute with dependencies and build artifacts cached. Python 3.9+ and a C++17-capable `clang++` are required. The current validation platform is macOS arm64. AddressSanitizer, UndefinedBehaviorSanitizer and original algorithm assertions remain enabled by default; object-lifetime leak checking is outside this batch's acceptance scope.

## What runs

The external harness constructs the original `TMultiRing` and connects bounded CHI ports through the original `connectDevice()`. Routing, forwarding, NI queues, arbitration, credit calculations and in-ring flow control execute the imported implementation.

The first batch covers idle operation, single packets in both directions, continuous traffic, backpressure recovery, multiple-source contention, and flow control off/on under identical offered traffic. Every cycle checks packet IDs, payload, actual in-flight storage, capacities and credit conservation. See [TEST_PLAN.en.md](TEST_PLAN.en.md) for fixtures and acceptance criteria.

Scope: **one die, one ring, ordinary endpoints, unicast REQ traffic**. Fixture numbers are test inputs and do not update the DV baseline. The original CHI/SoC framework is missing, so port visibility latency and scheduling phases are declared compatibility assumptions. Cycles and throughput describe this test environment's functional and relative behavior; **they are not calibrated production ESL or hardware performance**.

## Source protection and two external supplements

The [ZIP provenance manifest](../../provenance/esl-2026-09-15.json) records SHA-256 hashes for all 35 imported files. The runner checks them before compilation, after compilation and after simulation, and reports an error on a mismatch. Added code and fixtures live here; downloads, generated headers, builds and results live under `artifacts/esl_wrapper/`. Original `include/`, `src/` and downloaded Boost files remain unchanged.

| External supplement | Change | Boundary |
|---|---|---|
| `--initialization explicit` | Before the first tick, sets only `m_injectFailByFc=false` on 16 NIs. | Supplies an initial value omitted by the imported constructor. Field, value, count and timing are recorded. Source files stay unchanged; this profile must not be confused with raw initialization or the complete original environment. |
| Default Boost header overlay | `prepare_boost.py` generates a separate header, replacing only two occurrences of `n - capacity()` with `n - (m_end - m_buff)` in `add/sub`. | Backports the signed-offset expression from [official Boost 1.85](https://github.com/boostorg/circular_buffer/blob/boost-1.85.0/include/boost/circular_buffer/base.hpp). It changes no capacity, queue policy or NoC algorithm. Original/generated hashes, the two-line diff and the source URL are recorded. |

The Boost supplement is checked independently against `std::deque` by `dependency_contract.cpp`. Original Boost 1.60 triggers UBSan on a valid two-element wraparound access. The initialization supplement is an explicit test initial condition; it does not establish how the unavailable original framework initialized the field.

## How dependencies connect

| Dependency | Source and role |
|---|---|
| Boost 1.60.0 | Actual public headers providing bounded `circular_buffer`, with the separate two-line signed-offset overlay by default. |
| spdlog 1.8.5 | Actual public headers and bundled fmt for logs and performance counters; external `TSpdLogger` supplies the missing project logging interface. |
| toml11 3.7.1 | Actual public headers parsing port configurations; an outer shim adds only the fallback-value overload required by original call sites. |
| CHI, SoC and scheduling foundations | Data types, ports, clock, address mapping, text parsing and scheduling reconstructed in `compat/` from call sites. These are test adapters, not recovered vendor components. Ports start with zero credits, reserve finite receive capacity and commit data/credits at cycle boundaries. |
| SystemC, global FCU and power framework | Imported code calls no `sc_*` API; the harness advances cycles explicitly and emulates no SystemC kernel. Global FCU remains disabled and accidental calls fail. Power interfaces record activity only, with no power estimates. Original in-ring flow control still executes. |

Public versions, source URLs and archive hashes are pinned in [dependencies.json](dependencies.json). The full transport and scheduling contract is in [compat/RUNTIME_CONTRACT.md](compat/RUNTIME_CONTRACT.md).

## Reproduce the original issues

1. Preserve original object initialization. `raw` is the default when the option is omitted; an uninitialized-bool check can stop congested cases:

   ```sh
   python3 tests/esl_wrapper/run.py --initialization raw
   ```

2. Preserve original Boost pointer arithmetic. With default sanitizers, the independent container contract is expected to fail before NoC stimuli run:

   ```sh
   python3 tests/esl_wrapper/run.py --initialization explicit --original-boost
   ```

These failures document differences; they are not passing simulation results. Comparisons must use identical source hashes, dependency profile, initialization profile, fixtures and stimuli.

## Find the evidence

1. `summary.json`: overall and per-case status, initialization profile and original file hashes.
2. `build.json`, `runtime-contract.log`, `dependency-contract.log`: build environment and independent contract evidence.
3. Per-case `result.json`, `events.csv`, `cycles.csv`: packet events, latency, backpressure, flow-control activity and actual in-flight records.
4. Per-case `stimulus.csv`, `effective_topology.csv`, `console.log`: effective inputs and diagnostics.

To rerun one case: `python3 tests/esl_wrapper/run.py --initialization explicit --cases S3`.
