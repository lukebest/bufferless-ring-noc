# H/V HalfRing route-construction probe

[中文](ROUTING_PROBE.md)

This entry point only runs the original `TMultiRing` constructor and reads the REQ route table. **It sends no traffic, advances no work/xfer phases, and does not validate RBRG throughput or timing.**

## Run

From the repository root:

```sh
python3 tests/esl_wrapper/bootstrap.py
python3 tests/esl_wrapper/run_routes.py
```

The script also works when invoked by its absolute path from another working directory. Outputs stay in the repository's ignored `artifacts/esl_wrapper/route-runs/` directory. The runner does not read historical experiments or another machine's compiler flags. It calls the current `run.py` to verify source hashes, build, and check the independent port/dependency contracts, then links `route_probe.cpp` against this build's original NoC objects. ASan and UBSan remain enabled. Original object destruction is outside scope; leak checking is disabled.

## Expected observations with the current sources

Each ring has four CS positions and one NORMAL endpoint on CS0/UP. H/V intersections connect through DOWN-side RBRGs. Each of the four channels has one subchannel; only the REQ table is inspected.

| Case | Expected observation |
|---|---|
| 1H1V | Construction succeeds and the two endpoints have REQ routes to each other. |
| 2H1V | Construction succeeds, but the two H-ring endpoints cannot reach each other. Other endpoint pairs have routes. |
| 2H2V | UBSan stops the original constructor at the fixed V-ring index in `TMultiRing.cpp:1125`, before any traffic simulation. |

The full probe currently returns **1**, with summary `status: known_model_limitations` and `all_expectations_matched: true`. Reproducing known limitations is not a passing mesh simulation. Exit **0** means all selected cases are reachable. Unexpected observations, timeouts, or tool failures return **2**.

To inspect only the smallest construction:

```sh
python3 tests/esl_wrapper/run_routes.py --cases 1H1V
```

Open `summary.json` in the printed `Evidence` directory for process return codes, construction status, complete REQ reachability matrices, and sanitizer diagnostics. Each case also saves its generated configurations, input hashes, and `console.log`. Absolute paths in generated configurations belong to that local run; rerunning after moving the checkout generates fresh paths.

This probe does not use the traffic suite's `--initialization explicit` override. It neither modifies original `include/` or `src/` files nor fixes the observed route limitations.
