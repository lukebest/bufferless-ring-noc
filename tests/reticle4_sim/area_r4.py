#!/usr/bin/env python3
"""Area of request-grant control on the 4-reticle ring, above the shared harness.

Every scheme is extra area over `base`. Base is 0: the harness reserve and
ring-cap counters exist in every scheme and are not charged.

The fraction denominator is the whole-system NoC D2D buffer, counted once:
56 links x 3 VCs x (txbuf 64 + AFIFO 64 + rxq 8) x 512 bits. Fraction is
extra gate-equivalents over that buffer priced as SRAM (bits x GE_PER_BIT),
so flops, compare cells, and sideband wires count as well as tables.

Technology numbers are parameters, not measurements.
"""
import argparse
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]

# 7nm-class assumptions. SRAM-style tables, flop-based counters and registers,
# one GE per compare/add cell bit. Not from the handoff doc.
GE_PER_BIT = 1.5
FF_GE = 6
GE_PER_CELL = 8
UM2_PER_GE = 0.5
WIRE_GE_LOCAL = 1       # one on-die sideband wire
WIRE_GE_CROSS = 4       # one sideband wire that crosses a reticle boundary
PIPE_STAGES = 8         # on-die pipeline flops per sideband wire, at FF_GE

# Whole system the control logic is sized for.
RETICLES = 4
CORES = 192
LINKS = 56              # D2D links in the system
LINKS_OUT = 14          # outgoing links of one reticle
SINKS_PER = 48          # sinks (cores) per reticle
ROWS_PER = 6            # outgoing H-port links of one reticle (one per row)
COLS_PER = 8            # outgoing V-port links of one reticle (one per column)

# Reference buffer. fraction = scheme GE / (these bits x GE_PER_BIT).
REF_LINKS = 56
REF_VCS = 3
REF_TXBUF = 64
REF_AFIFO = 64
REF_RXQ = 8
REF_FLIT_BITS = 512

# rg_dst / rg_spec. Pending-table depth and the source window are parameters.
RD_DEFAULT = 16
OPEN_DEFAULT = 16
BUDGET_MAX = 256
ELIG_WIDTH = 9          # eligibility compare width at a sink arbiter
MSG_STATE_BITS = 12 + 6 + 6  # rid + granted + sent, flop registers
SPEC_ENTRY_BITS = 3 + 3 + 3  # kspec + spec_ok + spec_ref, extra SRAM fields
REFUSAL_BITS = 6

# rg_lda defaults (area_lda).
LDA_ORG = "reticle"
LDA_Q = 8
LDA_P = 1
LDA_WL = 96
LDA_WS = 32
LDA_PRI = "ldf"
LDA_PBITS = 3
LDA_REPORT = 0
LDA_ROUTE = "xy"
REQ_WIRE_BITS = 15      # request sideband width per core
GRANT_N_BITS = 6        # grant sideband, beside the message index
FWD_BITS = 15           # inter-arbiter forward word, beside index and n
BACKLOG_LINKS = 14      # per-core backlog counters when reports are on
BACKLOG_BITS = 12
REPORT_CYCLES = 16      # cycles the backlog report is serialized over
DEMAND_BITS = 16        # ldf demand counter width
SEL_AGE_BITS = 8        # select-compare width, plus priority bits when ldf
ELIG_COMPARES = 2       # link window and sink budget, width = the wider one
ROUTE_COMPARES = 2
ROUTE_WIDTH = 16


def clog2(n):
    """Bits needed to represent n distinct values. Counters use clog2(max + 1)."""
    n = int(n)
    if n <= 1:
        return 0
    return (n - 1).bit_length()


def ref_bits():
    depth = REF_TXBUF + REF_AFIFO + REF_RXQ
    return REF_LINKS * REF_VCS * depth * REF_FLIT_BITS


def ref_ge():
    return ref_bits() * GE_PER_BIT


def block(sram_bits=0, ff_bits=0, logic_ge=0, wire_ge=0):
    """One component. Tables at GE_PER_BIT, flops at FF_GE, cells and wires already in GE."""
    ge = sram_bits * GE_PER_BIT + ff_bits * FF_GE + logic_ge + wire_ge
    return {
        "sram_bits": sram_bits,
        "ff_bits": ff_bits,
        "logic_ge": logic_ge,
        "wire_ge": wire_ge,
        "ge": ge,
    }


def pack(components):
    ge = float(sum(c["ge"] for c in components.values()))
    denom = ref_ge()
    return {
        "ge": ge,
        "mm2": ge * UM2_PER_GE / 1e6,
        "fraction": (ge / denom) if denom else 0.0,
        "components": components,
    }


def _cma_module():
    """The 48-core CMA instance from the 3D-DRAM area model. Imported once."""
    name = "area_model"
    if name not in sys.modules:
        sys.path.insert(0, str(HERE.parent / "3ddram_soc_sim"))
    import area_model
    return area_model


def area_base():
    return pack({})


def area_base_open(backlog=None):
    """base with the whole backlog eligible instead of the open=16 window: the same per-link message index FIFOs
    rg_lrf keeps at a source (the messages themselves are in source memory in every scheme)."""
    backlog = LRF_BACKLOG if backlog is None else int(backlog)
    return pack({"src_link_fifos": block(sram_bits=CORES * LRF_LINKS_PER_CORE * backlog * LRF_MSG_ID_BITS)})


def area_rg_dst(rd=RD_DEFAULT, open_n=OPEN_DEFAULT, budget=BUDGET_MAX):
    """Per-sink arbiter. REQ and GRANT ride the existing ring VCs, so no sideband wires."""
    rd = int(rd)
    open_n = int(open_n)
    budget_w = clog2(int(budget) + 1)
    pending_w = 8 + 6 + 6 + 1  # src, n, granted, valid
    sinks = CORES
    parts = {
        "sink_budget": block(ff_bits=sinks * budget_w),
        "sink_pending": block(sram_bits=sinks * rd * pending_w),
        "sink_rr": block(ff_bits=sinks * clog2(rd)),
        "sink_grant_select": block(logic_ge=sinks * rd * 1 * GE_PER_CELL),
        "sink_eligibility": block(logic_ge=sinks * rd * ELIG_WIDTH * GE_PER_CELL),
        "src_msg_state": block(ff_bits=CORES * open_n * MSG_STATE_BITS),
    }
    return pack(parts)


def area_rg_spec(rd=RD_DEFAULT, open_n=OPEN_DEFAULT, budget=BUDGET_MAX):
    """rg_dst plus a refusal counter and the speculative fields of each pending entry."""
    dst = area_rg_dst(rd=rd, open_n=open_n, budget=budget)
    extra = {
        "sink_refusal": block(ff_bits=CORES * REFUSAL_BITS),
        "sink_spec_fields": block(sram_bits=CORES * int(rd) * SPEC_ENTRY_BITS),
    }
    return pack({**dst["components"], **extra})


def area_cma_local():
    """Four CMA instances (one per reticle), each the 48-core block from area_model.

    Storage bits and comparator / max-min GE are taken from that report. Its own
    sideband (one wire-GE per on-die wire, 48 local sources) is not reused: each
    instance here speaks to all 192 sources, local wires at WIRE_GE_LOCAL and
    remote wires at WIRE_GE_CROSS.
    """
    am = _cma_module()
    cma = am.report()["cma"]
    bits = cma["bits"]
    cmp_ge = cma["comparators"]["ge"]
    fsm_ge = cma["maxmin_fsm"]["ge"]
    wires = (am.CMA_REPORT_BITS + am.CMA_GRANT_BITS) / am.CMA_EPOCH_CYCLES
    local_src = CORES // RETICLES
    remote_src = CORES - local_src
    n = RETICLES
    parts = {
        "cma_storage": block(sram_bits=n * bits),
        "cma_comparators": block(logic_ge=n * cmp_ge),
        "cma_maxmin": block(logic_ge=n * fsm_ge),
        "sideband_local": block(wire_ge=n * local_src * wires * WIRE_GE_LOCAL),
        "sideband_cross": block(wire_ge=n * remote_src * wires * WIRE_GE_CROSS),
    }
    return pack(parts)


def _arbiter(s, links, sinks, forwarded, q, p, wl, ws, pri, pbits, route):
    """One LDA arbiter. `forwarded` is remote requests waiting on sink budget."""
    e = s * q + forwarded
    pbits_eff = pbits if pri == "ldf" else 0
    width = 8 + 8 + 6 + 8 + pbits_eff  # src, dst, n, age, priority
    win_w = clog2(wl + 1)
    bud_w = clog2(ws + 1)
    parts = {
        "entries": block(sram_bits=e * width),
        "link_windows": block(ff_bits=links * win_w),
        "sink_budgets": block(ff_bits=sinks * bud_w),
        "select": block(logic_ge=p * e * (SEL_AGE_BITS + pbits_eff) * GE_PER_CELL),
        "eligibility": block(logic_ge=e * ELIG_COMPARES * max(win_w, bud_w) * GE_PER_CELL),
    }
    if pri == "ldf":
        parts["demand"] = block(ff_bits=(links + sinks) * DEMAND_BITS)
        parts["bucket"] = block(logic_ge=(links + sinks) * pbits * GE_PER_CELL)
    if route == "adapt":
        parts["route"] = block(logic_ge=p * ROUTE_COMPARES * ROUTE_WIDTH * GE_PER_CELL)
    return parts


def _sum_blocks(blocks):
    acc = {"sram_bits": 0, "ff_bits": 0, "logic_ge": 0, "wire_ge": 0}
    for b in blocks:
        for k in acc:
            acc[k] += b[k]
    return block(**acc)


def area_lda(org=LDA_ORG, q=LDA_Q, p=LDA_P, wl=LDA_WL, ws=LDA_WS, pri=LDA_PRI,
             pbits=LDA_PBITS, report=LDA_REPORT, route=LDA_ROUTE):
    """Link-and-sink window arbiter. org 'reticle' is four local arbiters;
    org 'central' is one arbiter in R0 covering every core, link, and sink.
    """
    q, p, wl, ws, pbits = int(q), int(p), int(wl), int(ws), int(pbits)
    report = int(report)
    if org not in ("reticle", "central"):
        raise ValueError(f"unknown lda org {org}")
    per = CORES // RETICLES
    if org == "reticle":
        n_arb = RETICLES
        one = _arbiter(per, LINKS_OUT, per, per * q, q, p, wl, ws, pri, pbits, route)
    else:
        n_arb = 1
        one = _arbiter(CORES, LINKS, CORES, 0, q, p, wl, ws, pri, pbits, route)
    parts = {f"arb_{name}": _sum_blocks([blk] * n_arb) for name, blk in one.items()}

    parts["src_request_table"] = block(sram_bits=CORES * q * (8 + 6 + 1 + 2))
    parts["src_grant_fifo"] = block(sram_bits=CORES * q * (8 + 6))
    if report:
        parts["src_backlog"] = block(ff_bits=CORES * BACKLOG_LINKS * BACKLOG_BITS)

    grant_w = clog2(q) + GRANT_N_BITS
    report_w = (BACKLOG_LINKS * BACKLOG_BITS / REPORT_CYCLES) if report else 0
    per_core = REQ_WIRE_BITS + grant_w + report_w
    core_w = CORES * per_core
    link_w = (RETICLES * LINKS_OUT if org == "reticle" else LINKS) * clog2(wl + 1)
    sink_w = CORES * clog2(ws + 1)
    if org == "reticle":
        # Core, link, and sink sidebands stay on the reticle of their arbiter.
        local, cross = core_w + link_w + sink_w, 0.0
        cross += RETICLES * (RETICLES - 1) * (FWD_BITS + clog2(q) + GRANT_N_BITS)
    else:
        # The arbiter sits in R0: a quarter of each bundle is on-die, the rest crosses.
        total = core_w + link_w + sink_w
        local, cross = total / 4.0, total * 3.0 / 4.0
    parts["wires_local"] = block(wire_ge=local * WIRE_GE_LOCAL)
    parts["wires_cross"] = block(wire_ge=cross * WIRE_GE_CROSS)
    # Cross wires are pipelined on their on-die part only, and only once.
    parts["pipe_flops"] = block(ff_bits=(local + cross) * PIPE_STAGES)
    return pack(parts)


# rg_lrf: per-link credit arbiter, largest-remaining-first (area_lrf).
LRF_REQ_H = 8           # requesters of an H-row port: the cores of that row
LRF_REQ_V = 6           # requesters of a V-column port: the cores of that column
LRF_LINKS_PER_CORE = 2  # first hops a core can use under xy: its row port and its column port
LRF_REM_BITS = 12       # remaining-flit counter per core per first-hop link
LRF_BACKLOG = 64        # per-link message index FIFO depth at a core (whole backlog requests)
LRF_MSG_ID_BITS = 7
LRF_RESOURCES = 15      # reticle scope allocator inputs per core: 14 links + local


def area_lrf(bits=3, scope="port", lat=4, local=0, g=1):
    """Each D2D link's txbuf reservation is granted by an arbiter instead of being retried by every core.

    bits=0 is plain round robin: only a request bit per core and link, no remaining counters travel.
    The reservation counter itself exists in base and is not charged."""
    bits, lat, g = int(bits), int(lat), int(g)
    h_links, v_links = RETICLES * ROWS_PER, RETICLES * COLS_PER
    rem_w = LRF_REM_BITS if bits else 0

    def link_arbs(n_links, req):
        # rr pointer + priority encoder, plus (bits > 0) a max tree over requester remainders
        # and the relative quantiser (one shift-compare per requester), times grants per cycle.
        rr = n_links * clog2(req)
        sel = n_links * g * req * (1 + bits) * GE_PER_CELL
        quant = n_links * req * 2 * rem_w * GE_PER_CELL
        return rr, sel + quant

    rr_h, logic_h = link_arbs(h_links, LRF_REQ_H)
    rr_v, logic_v = link_arbs(v_links, LRF_REQ_V)
    parts = {
        "link_arb_rr": block(ff_bits=rr_h + rr_v),
        "link_arb_logic": block(logic_ge=logic_h + logic_v),
        "src_rem_counters": block(ff_bits=CORES * LRF_LINKS_PER_CORE * rem_w),
        "src_link_fifos": block(sram_bits=CORES * LRF_LINKS_PER_CORE * LRF_BACKLOG * LRF_MSG_ID_BITS),
        "src_grant_flags": block(ff_bits=CORES * LRF_LINKS_PER_CORE),
    }
    if local:  # ring-cap reservation of local flits through one arbiter per ring
        rr_r, logic_r = link_arbs(h_links + v_links, (LRF_REQ_H + LRF_REQ_V) // 2)
        parts["ring_arb_rr"] = block(ff_bits=rr_r)
        parts["ring_arb_logic"] = block(logic_ge=logic_r)
        parts["src_ring_counters"] = block(ff_bits=CORES * 2 * rem_w)
    if scope in ("reticle", "global"):  # input stage of a separable allocator: one grant per core
        parts["alloc_input_stage"] = block(logic_ge=CORES * LRF_RESOURCES * max(bits, 1) * GE_PER_CELL)
    per_core_wires = LRF_LINKS_PER_CORE * (1 + 1 + rem_w)  # request, grant, remainder
    if local:
        per_core_wires += 2 * (1 + 1 + rem_w)
    if scope == "global":  # second-hop remainders too, all wires into one arbiter in R0
        parts["src_hop2_counters"] = block(ff_bits=CORES * LRF_LINKS_PER_CORE * rem_w)
        per_core_wires += LRF_LINKS_PER_CORE * rem_w
        parts["global_alloc"] = block(logic_ge=LINKS * CORES // RETICLES * max(bits, 1) * GE_PER_CELL)
        total = CORES * per_core_wires
        local_w, cross_w = total / 4.0, total * 3.0 / 4.0
    else:
        local_w, cross_w = CORES * per_core_wires, 0.0
    parts["wires_local"] = block(wire_ge=local_w * WIRE_GE_LOCAL)
    parts["wires_cross"] = block(wire_ge=cross_w * WIRE_GE_CROSS)
    parts["pipe_flops"] = block(ff_bits=(local_w + cross_w) * lat)
    return pack(parts)


def area(scheme, **knobs):
    """Extra area of one scheme over base. knobs override that scheme's parameters."""
    if scheme == "base":
        return area_base()
    if scheme == "base_open":
        return area_base_open(**knobs)
    if scheme == "rg_dst":
        return area_rg_dst(**knobs)
    if scheme == "rg_spec":
        return area_rg_spec(**knobs)
    if scheme == "cma_local":
        return area_cma_local()
    if scheme == "rg_lda":
        return area_lda(**knobs)
    if scheme == "rg_lrf":
        return area_lrf(**knobs)
    raise ValueError(f"unknown scheme {scheme}")


def lda_grid():
    """Reticle: q x priority x report x route. Central: q x grant ports, ldf only."""
    rows = []
    for q in (2, 4, 8, 16):
        for pri in ("fifo", "ldf"):
            for report in (0, 1):
                for route in ("xy", "adapt"):
                    knobs = {"org": "reticle", "q": q, "p": 1, "wl": LDA_WL, "ws": LDA_WS,
                             "pri": pri, "pbits": LDA_PBITS, "report": report, "route": route}
                    rows.append((knobs, area("rg_lda", **knobs)))
    for q in (4, 8):
        for p in (1, 2, 4):
            knobs = {"org": "central", "q": q, "p": p, "wl": LDA_WL, "ws": LDA_WS,
                     "pri": "ldf", "pbits": LDA_PBITS, "report": 0, "route": "xy"}
            rows.append((knobs, area("rg_lda", **knobs)))
    return rows


def _fmt(name, d):
    return f"{name:<22} {d['ge']:14,.1f} {d['mm2']:10.4f} {100 * d['fraction']:9.3f}%"


def _print_breakdown(d):
    total = d["ge"] or 1.0
    print(f"  {'component':<22} {'GE':>14} {'mm2':>10} {'share':>8}")
    for name, c in d["components"].items():
        mm2 = c["ge"] * UM2_PER_GE / 1e6
        print(f"  {name:<22} {c['ge']:14,.1f} {mm2:10.4f} {100 * c['ge'] / total:7.1f}%")


def main():
    global GE_PER_BIT, FF_GE, GE_PER_CELL, UM2_PER_GE, WIRE_GE_LOCAL, WIRE_GE_CROSS, PIPE_STAGES
    parser = argparse.ArgumentParser(description="Area of 4-reticle request-grant control logic")
    parser.add_argument("--output", type=Path, default=REPO / "artifacts/reticle4_sim/wp5/area.json")
    parser.add_argument("--ge-per-bit", type=float, default=GE_PER_BIT)
    parser.add_argument("--ff-ge", type=float, default=FF_GE)
    parser.add_argument("--ge-per-cell", type=float, default=GE_PER_CELL)
    parser.add_argument("--um2-per-ge", type=float, default=UM2_PER_GE)
    parser.add_argument("--wire-ge-local", type=float, default=WIRE_GE_LOCAL)
    parser.add_argument("--wire-ge-cross", type=float, default=WIRE_GE_CROSS)
    parser.add_argument("--pipe-stages", type=int, default=PIPE_STAGES)
    parser.add_argument("--rd", type=int, default=RD_DEFAULT, help="rg_dst/rg_spec pending-table entries")
    parser.add_argument("--open", dest="open_n", type=int, default=OPEN_DEFAULT, help="open messages per source")
    parser.add_argument("--budget", type=int, default=BUDGET_MAX, help="sink budget the counter must hold")
    args = parser.parse_args()

    GE_PER_BIT = args.ge_per_bit
    FF_GE = args.ff_ge
    GE_PER_CELL = args.ge_per_cell
    UM2_PER_GE = args.um2_per_ge
    WIRE_GE_LOCAL = args.wire_ge_local
    WIRE_GE_CROSS = args.wire_ge_cross
    PIPE_STAGES = args.pipe_stages

    fixed_knobs = {"rd": args.rd, "open_n": args.open_n, "budget": args.budget}
    schemes = {
        "base": area("base"),
        "rg_dst": area("rg_dst", **fixed_knobs),
        "rg_spec": area("rg_spec", **fixed_knobs),
        "cma_local": area("cma_local"),
    }
    default_knobs = {
        "org": LDA_ORG, "q": LDA_Q, "p": LDA_P, "wl": LDA_WL, "ws": LDA_WS,
        "pri": LDA_PRI, "pbits": LDA_PBITS, "report": LDA_REPORT, "route": LDA_ROUTE,
    }
    default = area("rg_lda", **default_knobs)
    grid = lda_grid()

    header = f"{'scheme':<22} {'GE':>14} {'mm2':>10} {'% of D2D buf':>10}"
    print(f"reference buffer {ref_bits():,} bits, {ref_ge():,.0f} GE, {ref_ge() * UM2_PER_GE / 1e6:.3f} mm2")
    print(header)
    print("-" * len(header))
    for name, d in schemes.items():
        print(_fmt(name, d))
    print()
    print("rg_lda grid (reticle: q x pri x report x route; central: q x p, ldf, xy, report off)")
    gheader = f"{'org':<10} {'q':>3} {'p':>3} {'pri':<5} {'rpt':>3} {'route':<6} {'GE':>14} {'mm2':>10} {'% buf':>8}"
    print(gheader)
    print("-" * len(gheader))
    for knobs, d in grid:
        mark = ""
        if all(knobs[k] == default_knobs[k] for k in default_knobs):
            mark = "  <-- default"
        print(f"{knobs['org']:<10} {knobs['q']:3d} {knobs['p']:3d} {knobs['pri']:<5} {knobs['report']:3d} "
              f"{knobs['route']:<6} {d['ge']:14,.1f} {d['mm2']:10.4f} {100 * d['fraction']:7.3f}%{mark}")
    print()
    print(f"rg_lda default {default_knobs}")
    print(_fmt("rg_lda", default))
    _print_breakdown(default)

    out = {
        "assumptions": {
            "ge_per_bit": GE_PER_BIT,
            "ff_ge": FF_GE,
            "ge_per_cell": GE_PER_CELL,
            "um2_per_ge": UM2_PER_GE,
            "wire_ge_local": WIRE_GE_LOCAL,
            "wire_ge_cross": WIRE_GE_CROSS,
            "pipe_stages": PIPE_STAGES,
            "cores": CORES,
            "reticles": RETICLES,
            "links": LINKS,
            "links_out_per_reticle": LINKS_OUT,
            "sinks_per_reticle": SINKS_PER,
            "fraction": "extra GE / (D2D buffer bits x GE_PER_BIT); base harness counters are not charged",
            "cma": "4 x area_model cma bits and comparator/max-min GE; sideband recounted for 192 sources",
        },
        "reference": {
            "bits": ref_bits(),
            "ge": ref_ge(),
            "mm2": ref_ge() * UM2_PER_GE / 1e6,
            "formula": "56 links x 3 VCs x (txbuf 64 + AFIFO 64 + rxq 8) x 512 bits",
        },
        "schemes": schemes,
        "rg_lda_default": {"knobs": default_knobs, **default},
        "rg_lda_grid": [{"knobs": knobs, **d} for knobs, d in grid],
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(out, indent=2) + "\n")
    print(f"wrote {args.output}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
