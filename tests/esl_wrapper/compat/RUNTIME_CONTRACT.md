# External runtime compatibility contract

These files adapt missing environment dependencies without editing the imported
`include/` or `src/` tree. They are reconstructed from call sites, not recovered
copies of the unavailable CHI/SystemC/SoC framework. Cycle and throughput results
therefore describe this declared wrapper configuration until compared against the
original runtime.

## Schedule

1. The harness advances the shared SoC time by one configured NoC clock period.
2. It runs each original `TRing::work()` exactly once. The ring schedules its own
   networks, cross stations and one-ring device bridges.
3. It runs each original `TRing::xfer()` exactly once. The compatibility
   `ChiModule::xfer()` calls `preXfer()` then `xfer_phase()`.
4. The harness calls `CHIPort::commit_all()` once after all work/xfer callbacks.
   Only this boundary publishes staged CHI data and credit to the peer. New data
   and credits are available for the following cycle's work callbacks.

The core's original network/cross-station phase order is unchanged. The missing
framework's CHI phase order and one-cycle link visibility are **compatibility
assumptions**, not a claim of original-factory equivalence.

## Credit and data

Each channel and subchannel has at most one staged outgoing flit and one staged
credit per cycle. The port starts with **zero transmit credits**. Successful
sending decrements a real credit; sending without credit throws. A send takes a
value snapshot before the original bridge deletes its flit object.

Before traffic, the harness explicitly configures a positive finite receive
capacity for every active port. One granted credit reserves one receive slot,
including credits not yet used, data in flight and received data not consumed.
A grant beyond this capacity throws. Consuming data releases its reservation,
but **does not automatically return credit**. Only an explicit `chi_send_credit`
returns credit. This allows receiver credit withholding and recovery tests.

`CHIPort::validate_all()` checks:

- granted minus consumed credits never exceed the configured receive capacity;
- received minus consumed equals the ready queue size;
- transmitted plus available plus staged-return credits equals peer grants;
- transmitted equals peer-received plus locally staged data.

The wrapper rejects unsupported multicast, DMT, group or detour traffic. The
first batch uses ordinary same-die unicast REQ packets only; it does not claim
CHI protocol/coherence verification.

## Auxiliary adapters

- `TStringTool.hpp`: comma/whitespace fields, caller-added delimiter characters,
  `#`/`//` comments, explicit decimal/hex values and `true`/`false`/`0`/`1` booleans.
- `TWrrArbitor.h++`: deterministic weighted round robin; excluded detour and
  weighted-routing paths are not validated by the single-ring ordinary tests.
- `TSpdLogger.h`: real spdlog file output for information/performance messages;
  trace/debug messages suppressed without data-path mutations. Log interval is
  positive; the harness must ensure `round(interval * nocFrequency) >= 1`.
- `FlowControlUnit.h`: optional SoC-global FCU calls fail fast. The harness leaves
  global FCU disabled; original in-ring flow-control logic can still be tested.
- `power_monitor.h`: stores activity records only; no power conversion or result.
- `systemc.h`: satisfies an unused include; no SystemC kernel is emulated.

## Focused verification

`runtime_contract.cpp` checks absent-credit rejection, staged-credit latency,
staged-data latency, receiver capacity, payload snapshot, credit withholding,
recovery, and unsupported-traffic rejection. It passes a normal C++17 build and
an AddressSanitizer/UndefinedBehaviorSanitizer build with fail-fast recovery off.
