# External NoC ESL simulation

[中文](README.ch.md) · [Existing architecture guide](README.md) · [Full test instructions](tests/esl_wrapper/README.en.md)

`zjc-tryrun` adds a reproducible external test harness around the original NoC implementation. All 35 original files match `main@362c1c68e440279e2473b9ea73b479b2f628fa69` by SHA-256. `include/`, `src/` and `lib/` remain unchanged. See the [source and verification manifest](provenance/esl-2026-09-15.json).

## Run the first stimulus batch

From the repository root, with Python 3.9+ and a C++17-capable `clang++`:

```sh
python3 tests/esl_wrapper/bootstrap.py
python3 tests/esl_wrapper/run.py --initialization explicit
```

Allow 10 minutes for a first run including downloads, or 1 minute with build artifacts cached. ASan/UBSan are enabled by default. Results go under ignored `artifacts/esl_wrapper/`; the command prints the evidence directory. The validated platform is macOS arm64.

The known result is **6/7 passing in explicit mode**. Deep backpressure in S3 triggers an original null DAT pointer, so the full suite should return nonzero. Raw mode preserves original initialization and can additionally reproduce an uninitialized-bool error. See the [migration validation record](docs/en/tryrun-results.md) for the actual rerun results.

## Contents

| Entry | Contents |
|---|---|
| [tests/esl_wrapper/](tests/esl_wrapper/) | External CHI ports, clock/scheduling adapters, build of the complete original model, capacity and credit conservation checks |
| [Test plan](tests/esl_wrapper/TEST_PLAN.en.md) | Idle, bidirectional single packets, continuous traffic, backpressure recovery, multiple-source contention, flow control off/on; versioned fixtures and stimuli |
| [Dependencies and initial conditions](tests/esl_wrapper/README.en.md#source-protection-and-two-external-supplements) | Pinned public dependencies, a separate two-line Boost header overlay, explicit NI initial values and their limits |
| [Cross-ring routing probe](tests/esl_wrapper/ROUTING_PROBE.en.md) | Construction and REQ routing-table checks for 1H1V, 2H1V and 2H2V half-ring topologies |
| [Validation record](docs/en/tryrun-results.md) | Migration reruns, known failures and reproduction commands |

## Scope

Traffic tests cover one die, one ring, ordinary endpoints and unicast REQ. The original CHI/SoC framework is unavailable, so adapter scheduling and port latency are declared test assumptions; results are not calibrated hardware performance. Cross-ring probes check construction and route tables only, without validating cross-ring traffic or RBRG throughput.

Source hashes are checked before and after building and after simulation. Dependency downloads, generated Boost headers, objects and full run logs remain in ignored `artifacts/`. The existing architecture guide is preserved in [README.md](README.md); consult test evidence for the validated executable scope.
