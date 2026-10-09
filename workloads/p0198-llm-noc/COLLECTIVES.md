# Option A collectives (HA-mediated; no AIC↔AIC P2P)

The smoke bbox has no AIC↔AIC P2P (`TrafficGen.h` `build_collective` only
selects HA targets; `H-HA-MEDIATED`). Every “send” is a write of a cell to
an HA; every “recv” is a read of that cell from the same HA. Reduction
arithmetic is not modeled — only the traffic schedule.

## Ring ReduceScatter / AllGather / AllReduce

**Algorithm source.** NCCL’s ring algorithm, which is the bandwidth-optimal
ring of Patarasuk & Yuan, *Bandwidth optimal all-reduce algorithms for
clusters of workstations*, JPDC 2009 (doi:10.1016/j.jpdc.2008.09.002).
NCCL: ring AllReduce = ring ReduceScatter + ring AllGather; each half is
`N−1` steps on an N-rank ring.

**Schedule implemented** (`TrafficGen.h` `ring_rs` / `ring_ag`):

For step `s = 0 .. N-2`:

1. **Send half-step (write).** Rank `i` writes chunk `(i − s) mod N` toward
   neighbor `i+1` (cell id = that chunk).
2. **Recv half-step (read).** Rank `i` reads chunk `(i − 1 − s) mod N` that
   neighbor `i−1` just wrote.

Ring AllReduce runs RS then AG (`4(N−1)` phases). Expected txns:
`2·N·(N−1)·chunks` per half; `4·N·(N−1)·chunks` for AllReduce.

### 假设 tags (every mapping choice)

| Id | Choice | Why |
|---|---|---|
| `H-RING-NEIGHBOR-RANK` | Neighbor = `(rank ± 1) mod N` in **program rank order**, not physical CS order. 9↔10 and 19↔0 are cross-die. | NCCL walks the communicator. `program_traffic` (`soc.cpp`) adds die1 ranks 0–9 then die2 10–19. Physical CS on a die is 0,2,4,6,8,11,13,15,17,19 (`gen_config.py` `aic_map` / `noc_setup.md:123-124`). |
| `H-RING-BARRIER-PHASE` | Each send/recv half-step is a **global** phase barrier. | TrafficGen only has `advance_collective_phase`. A per-neighbor credit needs AIC↔AIC P2P. |
| `H-RING-CHUNK-512` | One 512 B cell per rank chunk (`collective_chunks=1`). | `4·20·19·32` is not smoke. Single-root controls keep chunks=32/4. |
| `H-HA-MEDIATED` | Send = write HA cell; recv = neighbor read. | Sim has no AIC↔AIC P2P. |
| dest-shuffle | HA **targets** are shuffled; ring **plans** are not (`apply_dest_shuffle(false)`). | Shuffling the plan list would break step order. |

## Hierarchical / segmented AllReduce

**Algorithm source.** Two-level (segmented / hierarchical) aggregation:
reduce inside a segment, then across segment roots, then broadcast. Same
idea as a two-layer Rabenseifner / NCCL tree, cut to two dies.

**Schedule** (`TrafficGen.h` `hier_allreduce`, 6 phases):

| Phase | Who | What |
|---|---|---|
| 0 | all ranks | write own cell |
| 1 | die-roots 0 and `N/2` | each reads its half of the cells |
| 2 | both die-roots | each writes a partial-result cell |
| 3 | both die-roots | cross-die read of the other partial |
| 4 | both die-roots | write the global result cell |
| 5 | all other ranks | read the global cell from their die-root |

Expected txns: `N + N + 2 + 2 + 2 + (N−2)` × chunks.

### 假设 tags

| Id | Choice | Why |
|---|---|---|
| `H-HIER-DIE-SPLIT` | First `N/2` ranks are die1; die-roots = 0 and `N/2`. | Matches `program_traffic` die order. |
| `H-HIER-HA-MEDIATED` | Same write/read-HA mapping as the ring. | No AIC↔AIC P2P. |
| `H-RING-CHUNK-512` | chunks=1. | Smoke. |

This is **not** a published NCCL tree binary; it is the smallest multi-root
mapping onto the existing HA-mediated path.

## Single-root controls (root sweep)

Kept as controls. Roots (`H-ROOT-SWEEP`):

| Root | Die | AIC CS (ring 0 even port) | Position |
|---|---|---|---|
| 0 | die 1 | 0 | ring end |
| 5 | die 1 | 11 | ring middle |
| 10 | die 2 | 0 | on die2 |

`tp_reducescatter` is still the `H-RS-AS-REDUCE` single-root proxy, not ring RS.
