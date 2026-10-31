#!/usr/bin/env python3
"""Area of the control schemes relative to the doc's packet storage.

The denominator is one number everywhere: doc §9 DATA+REQ, 9208 packet
entries × 512 bits. i-tag and e-tag are counted on both planes, so the
numerator uses the same two-plane scope.

One CMA instance serves the request plane of the current operation (REQ on
a read, DATA on a write). Its eject-full detector inputs are counted for
both planes, because that one instance watches either plane.

Technology numbers are assumptions, kept as parameters:
  7nm-class library, 0.5 um^2 per gate-equivalent, 1.5 GE per SRAM bit,
  8 GE per arithmetic/compare cell. They are not from the handoff doc.

The doc endpoint (4-deep per-tap send FIFO, 10-deep shared receive path,
10-deep SRAM staging) belongs to every scheme and is not charged here.
"""
import argparse
import json
from pathlib import Path

# Doc §9: DATA plane 4604 entries, DATA+REQ 9208. 64 B = 512 bits.
PACKET_ENTRIES_PER_PLANE = 4604
PLANES = 2
PACKET_ENTRIES = PACKET_ENTRIES_PER_PLANE * PLANES  # 9208
PACKET_BITS = 512
BASE_BITS = PACKET_ENTRIES * PACKET_BITS

CORES = 48
RINGS = 14
ROWS = 6
COLS = 8
CROSSINGS = ROWS * COLS

# i-tag: one age counter and one owner id per source FIFO (4 taps x 48 AIC x 2 planes)
ITAG_FIFOS = CORES * 4 * PLANES
ITAG_BITS = ITAG_FIFOS * (16 + 8)  # age + owner

# e-tag: reservation state per ejector input. InnerSwitch has 2 inputs x 2 sides,
# plus the AIC receive side. Count the switch inputs and the 48 AIC NIs per plane.
ETAG_PORTS = (CROSSINGS * 2 * 2 + CORES) * PLANES
ETAG_BITS = ETAG_PORTS * (8 + 16)  # slot count + timestamp

# Hybrid adds turn-reservation credits and the central table.
TOKEN_BITS = CORES * RINGS * 8 * PLANES
CREDIT_BITS = CROSSINGS * 8 * PLANES
DEMAND_BITS = CORES * RINGS * 8  # one arbiter view, shared registration
ALLOC_GE = CORES * COLS * 8      # one compare cell per core x column in the max-min loop
SIDEBAND_WIRES = (CORES * RINGS + CROSSINGS) * PLANES  # one wire each, counted as GE not bits

# CMA storage. Hot-table width and the per-node entry are the sizes used by the
# K=8, 14-macro organization (id/cap/out/uncred/window/calm/flags; token+want+id).
CMA_K = 8
CMA_HOT_ENTRY_BITS = 62
CMA_ALLOC_BITS = 10
CMA_RR_BITS = 3
CMA_MACRO_CTRL_BITS = 20
CMA_NODE_ENTRY_BITS = 12  # 4b token, 1b want, 7b id/valid
CMA_SINK_BITS = 17        # refuse 5b plus returns and backlog
# Arbiter-side onset window at every sink: 4 refuse samples × 5 bits,
# a 7-bit window sum, a 3-bit calm count, and the 5-bit latest refuse.
CMA_ONSET_BITS = (4 * 5 + 7 + 3 + 5) * CORES
# Eject-full detector input, one bit per sink per plane.
CMA_DETECTOR_BITS = CORES * PLANES
# The 1-bit credited field a request carries and the sink echoes.
# Either plane can be the request plane, and the return flit echoes it.
CMA_HEADER_BITS = PACKET_ENTRIES

# distcap: one counter per ordered pair of distinct cores. 5 bits cover N=16.
DISTCAP_COUNTERS = CORES * (CORES - 1)
DISTCAP_BITS = DISTCAP_COUNTERS * 5
# thr skid versus doc §9, per plane: +2 send entries per tap (6 instead of 4)
# is 2*4*48 = 384, and +2 on the shared receive path (12 instead of 10) is 96.
# 384+96 = 480 per plane, 960 on DATA+REQ. cap matches the doc depths, so 0.
SKID_PER_PLANE = (2 * 4 * CORES) + (2 * CORES)
SKID_ENTRIES = SKID_PER_PLANE * PLANES

GE_PER_BIT = 1.5
UM2_PER_GE = 0.5
GE_PER_CELL = 8

# 112 max-min steps in a 16-cycle epoch: 7 parallel compare/subtract units.
CMA_FSM_STEPS = CMA_K * RINGS
CMA_EPOCH_CYCLES = 16
CMA_FSM_PARALLEL = CMA_FSM_STEPS // CMA_EPOCH_CYCLES  # 7
# CMA+space, on top of CMA plus i-tag/e-tag.
SPACE_DEPARTURE_BITS = CROSSINGS * 5 * PLANES          # 48 x 5b x 2 planes
SPACE_POOL_BITS = CROSSINGS * 4 * PLANES               # B_space up to 8
SPACE_Q_BITS = CMA_K * 2 * 4                           # two 4-bit splits per hot sink
SPACE_NODE_BITS = CORES * CMA_K * 3                    # 3-bit space token x K
SPACE_HEADER_BITS = 2 * PACKET_ENTRIES                 # path id + alt echo
SPACE_BITS = SPACE_DEPARTURE_BITS + SPACE_POOL_BITS + SPACE_Q_BITS + SPACE_NODE_BITS + SPACE_HEADER_BITS
SPACE_COMPARATORS = CMA_K
SPACE_COMP_WIDTH = 8
SPACE_SIDEBAND_WIRES = CROSSINGS * 5 * PLANES // CMA_EPOCH_CYCLES  # 30 shared upstream wires
# Report ~70 bits/node/epoch upstream, grant ~80 bits downstream.
CMA_REPORT_BITS = 70
CMA_GRANT_BITS = 80


def block(bits, extra_ge=0):
    ge = bits * GE_PER_BIT + extra_ge
    return {
        "bits": bits,
        "ge": ge,
        "mm2": ge * UM2_PER_GE / 1e6,
        "fraction_of_storage": bits / BASE_BITS,
    }


def measured_arbitration():
    """arb_* from sweep.json for read hot47, thr, seed 1. Missing runs stay null."""
    sweep = Path(__file__).resolve().parents[2] / "artifacts/3ddram_soc_sim/sweep.json"
    rows = json.loads(sweep.read_text()) if sweep.exists() else []
    out = {}
    for scheme in ("cma", "cmaspace"):
        hit = None
        for row in rows:
            if row.get("scheme") != scheme or row.get("op") != "read":
                continue
            if row.get("mode") != "closed" or row.get("endpoint", "thr") != "thr":
                continue
            if row.get("variant", "default") != "default" or int(row.get("seed") or 1) != 1:
                continue
            if row.get("traffic") != "hotspot" or int(row.get("sources") or 0) != 47:
                continue
            if row.get("hotspot_vault"):
                continue
            hit = row
            break
        keys = ("arb_onset_cycles", "arb_token_wait_avg", "arb_token_wait_p99")
        out[scheme] = {key: (None if hit is None else hit.get(key)) for key in keys}
        if hit:
            out[scheme]["name"] = hit.get("name")
            out[scheme]["makespan"] = hit.get("makespan")
    return out


def arbitration_model():
    # decision is the compute latency. Local schemes decide in the same cycle.
    # CMA's loop is L + compute + L. The path split is one extra comparison, so
    # cmaspace's loop is 8 + 17 + 8 = 33 and the worst-case onset response is 97.
    cma_compute = (CMA_K * RINGS + CMA_FSM_PARALLEL - 1) // CMA_FSM_PARALLEL  # ceil(112/7) = 16
    local = {"decision": 0, "loop": 0, "onset_response": 0, "ctrl_latency": 0, "compute": 0}
    cma = {
        "decision": cma_compute,
        "loop": 8 + cma_compute + 8,
        "onset_response": 4 * CMA_EPOCH_CYCLES + (8 + cma_compute + 8),
        "ctrl_latency": 8,
        "compute": cma_compute,
        "note": "L=8 each way, compute=ceil(K*14/7)=16, loop=32, onset=4*16+32=96",
    }
    space_compute = cma_compute + 1
    cmaspace = {
        "decision": space_compute,
        "loop": 8 + space_compute + 8,
        "onset_response": 4 * CMA_EPOCH_CYCLES + (8 + space_compute + 8),
        "ctrl_latency": 8,
        "compute": space_compute,
        "note": "path split adds one comparison per hot sink: loop=8+17+8=33, onset=4*16+33=97",
    }
    return {"doc": dict(local), "dist": dict(local), "distcap": dict(local), "cma": cma, "cmaspace": cmaspace}


def report():
    dist_bits = ITAG_BITS + ETAG_BITS
    hybrid_bits = dist_bits + TOKEN_BITS + CREDIT_BITS + DEMAND_BITS
    dist = block(dist_bits)
    hybrid = block(hybrid_bits, ALLOC_GE + SIDEBAND_WIRES)
    hybrid["extra_bits_over_distributed"] = hybrid_bits - dist_bits
    hybrid["extra_fraction"] = (hybrid_bits - dist_bits) / BASE_BITS

    hot_table = CMA_K * CMA_HOT_ENTRY_BITS
    alloc = CMA_K * RINGS * CMA_ALLOC_BITS
    rr = CMA_K * RINGS * CMA_RR_BITS
    macro = RINGS * CMA_K * CMA_MACRO_CTRL_BITS
    node = CORES * CMA_K * CMA_NODE_ENTRY_BITS
    sink = CORES * CMA_SINK_BITS
    cma_bits = (
        hot_table + alloc + rr + macro + node + sink
        + CMA_ONSET_BITS + CMA_DETECTOR_BITS + CMA_HEADER_BITS
    )
    # Inject path: one 6-bit comparator per core per hot-table entry.
    comparators = CORES * CMA_K
    comparator_ge = comparators * 6 * GE_PER_CELL
    # 7 parallel compare-and-subtract units, plus one divider for the max-min
    # share (the divisor is the active-macro count). Width is CMA_ALLOC_BITS.
    # A unit is one compare and one subtract. The divider is a restoring array.
    # AIMD's divide-by-8 is a shift and is not charged again.
    compare_sub_ge = CMA_FSM_PARALLEL * (2 * CMA_ALLOC_BITS * GE_PER_CELL)
    divider_ge = CMA_ALLOC_BITS * CMA_ALLOC_BITS * GE_PER_CELL
    fsm_ge = compare_sub_ge + divider_ge
    up_wires = CMA_REPORT_BITS / CMA_EPOCH_CYCLES
    down_wires = CMA_GRANT_BITS / CMA_EPOCH_CYCLES
    sideband = CORES * (up_wires + down_wires)
    cma = block(cma_bits, comparator_ge + fsm_ge + sideband)
    cma["components_bits"] = {
        "hot_table": hot_table,
        "allocation_buffer": alloc,
        "round_robin_pointers": rr,
        "macro_controllers": macro,
        "per_node": node,
        "per_sink": sink,
        "onset_window": CMA_ONSET_BITS,
        "detector_inputs": CMA_DETECTOR_BITS,
        "request_header_bit": CMA_HEADER_BITS,
    }
    cma["comparators"] = {
        "count": comparators,
        "width_bits": 6,
        "ge_per_cell": GE_PER_CELL,
        "ge": comparator_ge,
    }
    cma["maxmin_fsm"] = {
        "sequential": False,
        "steps_per_epoch": CMA_FSM_STEPS,
        "fits_in_cycles": CMA_EPOCH_CYCLES,
        "parallel_compare_subtract_units": CMA_FSM_PARALLEL,
        "compare_subtract_ge": compare_sub_ge,
        "divider_bits": CMA_ALLOC_BITS,
        "divider_ge": divider_ge,
        "ge": fsm_ge,
        "note": (
            f"112 steps per 16-cycle epoch need 7 parallel {CMA_ALLOC_BITS}-bit compare/subtract "
            f"units plus one {CMA_ALLOC_BITS}-bit divider for the max-min share."
        ),
    }
    cma["sideband_wires"] = sideband
    cma["sideband_up_per_node"] = up_wires
    cma["sideband_down_per_node"] = down_wires
    cma["sideband_note"] = (
        "At K=8 a report is about 70 bits per node per epoch and a grant about "
        "80 bits. At E=16 that is 4.375 upstream wires and 5 downstream wires per node."
    )
    cma["scope_note"] = (
        "One CMA instance serves the request plane of the current operation. "
        "Detector inputs are counted on both planes."
    )
    with_tags = block(dist_bits + cma_bits, comparator_ge + fsm_ge + sideband)
    with_tags["ge"] = dist["ge"] + cma["ge"]
    with_tags["mm2"] = with_tags["ge"] * UM2_PER_GE / 1e6
    cma["with_itag_etag"] = with_tags
    cma["extra_bits_over_distributed"] = cma_bits
    cma["extra_fraction"] = cma_bits / BASE_BITS
    cma["ge_ratio_vs_distributed"] = with_tags["ge"] / dist["ge"]
    # Flat ablation has no per-macro controllers and no per-macro round-robin pointers.
    flat_bits = cma_bits - macro - rr
    cma_flat = block(flat_bits, comparator_ge + fsm_ge + sideband)
    cma_flat["dropped_bits"] = {"macro_controllers": macro, "macro_round_robin_pointers": rr}
    cma_flat["note"] = (
        "No macro controllers and no per-macro round-robin pointers. "
        "The remaining round-robin is inside the single flat group."
    )

    distcap = block(dist_bits + DISTCAP_BITS)
    distcap["counter_bits"] = DISTCAP_BITS
    distcap["counters"] = DISTCAP_COUNTERS
    distcap["counter_width_bits"] = 5
    distcap["note"] = "48×47 source-local outstanding counters, 5 bits each, for N=16, on top of i-tag/e-tag."
    skid_bits = SKID_ENTRIES * PACKET_BITS
    skid = block(skid_bits)
    skid["entries"] = SKID_ENTRIES
    skid["entries_per_plane"] = SKID_PER_PLANE
    skid["thr_entries"] = SKID_ENTRIES
    skid["cap_entries"] = 0
    skid["note"] = (
        "thr adds 480 packet entries per plane (960 on DATA+REQ, about 10.4% of the "
        "9208-entry denominator): +2 send entries per tap and +2 on the shared receive "
        "path. cap adds 0. Common to every scheme and excluded from the scheme ratios."
    )

    space_cmp_ge = SPACE_COMPARATORS * SPACE_COMP_WIDTH * GE_PER_CELL
    space_extra_ge = space_cmp_ge + SPACE_SIDEBAND_WIRES
    cmaspace_bits = cma_bits + dist_bits + SPACE_BITS
    cmaspace = block(cmaspace_bits, comparator_ge + fsm_ge + sideband + space_extra_ge)
    cmaspace["components_bits"] = {
        "cma": cma_bits,
        "itag_etag": dist_bits,
        "vh_departure_counters": SPACE_DEPARTURE_BITS,
        "space_token_pools": SPACE_POOL_BITS,
        "q_d": SPACE_Q_BITS,
        "per_node_space_token": SPACE_NODE_BITS,
        "path_header": SPACE_HEADER_BITS,
    }
    cmaspace["comparators"] = {
        "count": SPACE_COMPARATORS,
        "width_bits": SPACE_COMP_WIDTH,
        "ge": space_cmp_ge,
        "note": "K 8-bit comparators per epoch for the path split. Pool accounting is in the bits.",
    }
    cmaspace["sideband_wires_extra"] = SPACE_SIDEBAND_WIRES
    cmaspace["sideband_note"] = (
        "One extra 5-bit V->H departure counter per switch per plane per epoch: "
        "48*5*2/16 = 30 shared upstream wires. The path hint rides in the flit header "
        "and is already in path_header. q_d is two 4-bit splits per hot entry, K*2*4."
    )
    delta_bits = SPACE_BITS
    delta = block(delta_bits, space_extra_ge)
    delta["note"] = "CMA+space minus CMA+i-tag/e-tag. The tags and the CMA block are unchanged."
    cmaspace["delta_vs_cma_with_tags"] = delta
    cmaspace["scope_note"] = (
        "cmaspace = cma + i-tag/e-tag + the space block. One instance, both planes where noted."
    )

    doc = block(0)
    doc["note"] = (
        "No scheme-specific control storage. The doc-faithful endpoint "
        "(per-tap send FIFO of 4, shared receive path of 10, SRAM staging of 10) "
        "belongs to every scheme and is outside this overhead."
    )
    base_ge = BASE_BITS * GE_PER_BIT
    return {
        "assumptions": {
            "ge_per_bit": GE_PER_BIT,
            "um2_per_ge": UM2_PER_GE,
            "ge_per_compare_cell": GE_PER_CELL,
            "packet_entries_per_plane": PACKET_ENTRIES_PER_PLANE,
            "planes": PLANES,
            "packet_entries": PACKET_ENTRIES,
            "packet_bits": PACKET_BITS,
            "denominator": "doc §9 DATA+REQ, 9208 packet entries × 512 bits; tags counted on both planes",
            "endpoint_not_charged": (
                "文档端点（每 tap 发送 4、共享接收 10、SRAM staging 10）不记入方案。"
                "thr 在此之外有 960 个 skid 表项，单独成块，不进入方案比值；cap 的 skid 为 0。"
            ),
        },
        "baseline_storage_bits": BASE_BITS,
        "baseline_ge": base_ge,
        "baseline_mm2": base_ge * UM2_PER_GE / 1e6,
        "doc": doc,
        "distributed": dist,
        "hybrid": hybrid,
        "cma": cma,
        "cma_flat": cma_flat,
        "cmaspace": cmaspace,
        "distcap": distcap,
        "endpoint_skid": skid,
        "arbitration": {
            "model": arbitration_model(),
            "measured_read_hot47": measured_arbitration(),
        },
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    data = report()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(data, indent=2) + "\n")
    d = data["distributed"]
    h = data["hybrid"]
    c = data["cma"]
    t = c["with_itag_etag"]
    cap = data["distcap"]
    print(f"denominator {data['baseline_storage_bits']} bits ({data['assumptions']['packet_entries']} x {data['assumptions']['packet_bits']})")
    print(f"distributed {d['fraction_of_storage']*100:.3f}% of packet storage, {d['mm2']:.4f} mm2")
    print(f"hybrid extra {h['extra_fraction']*100:.3f}% of packet storage, total {h['mm2']:.4f} mm2")
    print(
        f"cma storage {c['bits']} bits, {c['fraction_of_storage']*100:.3f}% of packet storage, "
        f"{c['mm2']:.4f} mm2 including comparators"
    )
    print(
        f"cma+itag/etag {t['fraction_of_storage']*100:.3f}% of packet storage, {t['mm2']:.4f} mm2, "
        f"GE ratio vs dist {c['ge_ratio_vs_distributed']:.3f}"
    )
    cs = data["cmaspace"]
    dlt = cs["delta_vs_cma_with_tags"]
    print(
        f"cmaspace {cs['bits']} bits, {cs['fraction_of_storage']*100:.3f}% of packet storage, "
        f"{cs['mm2']:.4f} mm2"
    )
    print(
        f"cmaspace delta vs cma+tags {dlt['bits']} bits, {dlt['fraction_of_storage']*100:.3f}%, "
        f"{dlt['mm2']:.4f} mm2"
    )
    print(f"distcap counters {cap['counter_bits']} bits, with tags {cap['fraction_of_storage']*100:.3f}%")
    print(
        f"thr skid {data['endpoint_skid']['entries']} entries, "
        f"{data['endpoint_skid']['fraction_of_storage']*100:.2f}% of packet storage"
    )


if __name__ == "__main__":
    main()
