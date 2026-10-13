#!/usr/bin/env python3
"""Rebuild DV200 ring_cfg from topology.md, noc_setup.md and flowcontrol_setup.md.

topology.md wins on die ids and 3DIO links. Ring CS counts and the placement
samples that topology.md does not list come from noc_setup.md. Anything neither
document specifies is produced by a named inference rule and recorded in
assumptions.json.
"""
import argparse
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
DOCS = REPO / "docs"

H_CS = {0: 25, 1: 25, 2: 24, 3: 24, 4: 25, 5: 25, 6: 24, 7: 24, 8: 24, 9: 24, 10: 25, 11: 25}
V_CS = {12: 37, 13: 37, **{r: 33 for r in range(14, 26)}, 26: 38, 27: 38}
TOP_CS = 21
HA_SPECIAL = {0x205, 0x211, 0x21d, 0x229, 0x23b, 0x247, 0x253, 0x25f}

# flowcontrol_setup.md section 6.1. On only flips flowCtrl_En.
FC = {
    "rate": 72,
    "credit": 4,
    "window": 64,
    "timeout": 128,
    "spread": 8,
    "level": "8 16 24 32 40 48 56",
    "static_cs": "0x55555 0",
}

ASSUMPTIONS = [
    "Die ids follow topology.md 1.1: bottoms 0 and 7; tops 1-6 on bottom 0; tops 8-13 on bottom 7. Domain list entries 14 and 15 have no die.",
    "Port encoding is die<<16|port, as in daw.cfg entries such as 0x7010e.",
    "Bottom ConnectDev and ConnectPoint lines are copied from docs/bottom_manyring.csv: 96 HA (12 per V-ring pair), 96 3DIO ports 0x100-0x15f, 32 D2D, 10 D2U, STARS, 192 ConnectPoints (each H ring links 8 V rings with a cc and a cw point).",
    "Bottom port TOMLs for HA, HA special routing, 3DIO and ChangeRing are copied from docs/port*.toml. HA and 3DIO are share-only; ChangeRing is head-only.",
    "3DIO: 48 idx per bottom (daw.cfg 3Dio_daw_entry), each with two ports: 0x100+2*idx on an H-ring pair (port idx 0) and 0x101+2*idx on a V-ring pair (port idx 1). topology.md's '0x130-0x15f extended, no devices' is superseded by the real manyring.",
    "Each idx is one Mux link to top (1+idx/8) port 0x50+idx%8 (bottom 7: top 8+idx/8), per 3Dio_link_connect. Both bottom ports share that link's 32 B/cycle. Top-to-bottom flits are delivered to the port chosen by the target HA partition.",
    "HA partition to 3DIO uses all 16 rows of daw.cfg 3dio_port_by_HApartitionId, including 3DioPortIdx. Every HA-to-3DIO return path is then 0-hop or 1-hop V-to-H.",
    "Traffic targets all 96 HAs. daw.cfg HA DAW entries skip 0x20b and 0x25a (94 per bottom); the manyring and partition map include them.",
    "Network_parameter12-19 Special_Routing and Change_Ring_*_Slot lines are commented out in the source, and reservedChangeRingSlot is false on every bottom ring.",
    "Top 3DIO ConnectDev is a candidate, not a silent pick. noc_setup.md:436 (7.2) says top has no 3DIO ConnectDev; topology.md:80 lists ports 0x50-0x57; noc_setup.md:137 says devices hang UP. TMultiRing.cpp:527-529 asserts if the port is missing. --top-3dio-place selects a candidate; all bootable candidates are run. rsv_up_plus_down is not in the r2 audit: reserved CS 9/10/20 UP 1x2 for 0x50-0x52 (noc_setup.md:90) plus AIC DOWN 1x2 for 0x53-0x57 on CS 0,2,4,6,8 (:123-124). reserved_up_1x2 alone crashes TBridge.cpp:502.",
    "noc_setup.md lists 10 AIC x 2 ports. topology.md and hardware_setup.md say 24 AI cores per die but give no port table. The ConnectDev table is used.",
    "Top AIC/COC ports are share-only (singleSplitEn and doubleSplitEn false), matching the real bottom HA/3DIO files. SLLC ports use the same setting.",
    "Inference, link latency: bottom Network_parameter files were not provided. Ring 0 copies topology.md 5.1 (3/6, 4/7, 3/6, wrap 3/50). Other H links use latency 3 and weight 6, with weight 50 on CS12-13 and on CS24-0 of 25-CS rings. V links use latency 4 and weight 8. Top links default to latency 2 (noc_setup.md:103 range 1-3); --top-link-latency overrides. Weight 0 on CS9-10, CS10-11, CS20-0 and 1 elsewhere. One H link is bumped by 1 when the LEFT-port sum would be odd, because TRingConfig.cpp:439 asserts an even ring latency. 21×1 is odd so lat=1 becomes twenty 1s and one 2 (sum 22).",
    "SLLC maxSplitNum is 2 because the documented l1SwapDirection is 2 and TPortConfig asserts that pair.",
    "Bottom-to-bottom D2D is not wired; daw.cfg sllc_link_connect is not modeled.",
    "HBM access latency is 0 because no document gives it. HA clock is 1.8 GHz (bottom TopologyAndIDMap), not the 2.2 GHz in hardware_setup.md 2.11.",
    "mux resource_pool_size and interleave_size are parsed and unused.",
]


def write(path: Path, text: str):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text if text.endswith("\n") else text + "\n")


def hex_port(port):
    return f"0x{port:x}"


def cs_num(ring):
    if ring < 12:
        return H_CS[ring]
    return V_CS[ring]


def connect_1x1(dev, port, ring, cs, side, toml):
    triples = " ".join(f"{ring} {cs} {side}" for _ in range(4))
    return f"ConnectDev {dev} {hex_port(port)} {triples} {toml}"


def connect_1x2(dev, port, r0, c0, s0, r1, c1, s1, toml):
    a = " ".join(f"{r0} {c0} {s0}" for _ in range(4))
    b = " ".join(f"{r1} {c1} {s1}" for _ in range(4))
    return f"ConnectDev {dev} {hex_port(port)} {a} {b} {toml}"


def node_list(n):
    return " ".join(str(i) for i in range(n))


def toml_base(**kwargs):
    rows = ["# Port TOML from noc_setup.md / topology.md / flowcontrol_setup.md.", "[common]"]
    for key, value in kwargs.items():
        if isinstance(value, bool):
            rows.append(f"{key} = {'true' if value else 'false'}")
        else:
            rows.append(f"{key} = {value}")
    return "\n".join(rows) + "\n"


def channel_section(name, **kwargs):
    rows = [f"[{name}]"]
    for key, value in kwargs.items():
        rows.append(f"{key} = {value}")
    return "\n".join(rows) + "\n"


def wrr(ring_ids):
    # weights select among the 10 D2U ports (m_d2uSllcNumPerDie). HA's documented
    # list is 1x10. 3DIO's note says 1x9; the model asserts length 10.
    ids = ", ".join(str(i) for i in ring_ids)
    weights = ", ".join(["1"] * 10)
    return (
        "\n[[common.wrrD2uWeight]]\n"
        f"ringIds = [{ids}]\n"
        f"weights = [{weights}]\n"
    )


def itag_kwargs(policy, max_tags, age_boost, window, uarch=False):
    code = {"fixed": 0, "age": 1, "deficit": 2}.get(policy, 0)
    if not code and not uarch:
        return {}
    fields = {}
    if code:
        fields.update({
            "itagPolicy": code,
            "itagMaxTags": max_tags,
            "itagAgeBoost": age_boost,
            "itagWindow": window,
        })
    if uarch:
        fields["itagUarch"] = True
    return fields


def write_port_tomls(cfg: Path, itag=None, itag_threshold=64, insert_after_removal=True):
    itag = itag or {}
    # SLLC / ChangeRing keep insertAfterRemoval true: TPortConfig.cpp:61 asserts
    # l1SwapEn=true requires it. Device ports (AIC/COC/HA/3DIO) have l1SwapEn false.
    write(cfg / "port_aic.toml", toml_base(
        insertAfterRemoval=insert_after_removal, itagThreshold=itag_threshold, shareBufferEn=True,
        singleSplitEn=False, doubleSplitEn=False,
        inLatency=0, outLatency=1, ejectCbusyEn=False, l1SwapEn=False, l2SwapEn=False,
        **itag,
    ) + channel_section("req", shareBufferDepth=13, maxSplitNum=2, outputBufferDepth=9) +
        channel_section("rsp", shareBufferDepth=9, maxSplitNum=2, outputBufferDepth=9) +
        channel_section("snp", shareBufferDepth=13, maxSplitNum=2, outputBufferDepth=9) +
        channel_section("dat", shareBufferDepth=11, maxSplitNum=1, outputBufferDepth=14))

    write(cfg / "port_coc.toml", toml_base(
        insertAfterRemoval=insert_after_removal, shareBufferEn=True, broadcastSplitEn=True,
        singleSplitEn=False, doubleSplitEn=False,
        inLatency=1, outLatency=1, outputBufferDepth=8, ejectCbusyEn=False,
        l1SwapEn=False, l2SwapEn=False,
        **itag,
    ) + channel_section("req", shareBufferDepth=14, maxSplitNum=1) +
        channel_section("rsp", shareBufferDepth=14, maxSplitNum=2) +
        channel_section("snp", shareBufferDepth=14, maxSplitNum=1) +
        channel_section("dat", shareBufferDepth=22, maxSplitNum=1))

    ha_wrr = wrr([12, 14, 16, 18, 20, 22, 24, 26])
    ha_common = toml_base(
        insertAfterRemoval=insert_after_removal, shareBufferEn=True, shareBufferDepth=14,
        singleSplitEn=False, doubleSplitEn=False,
        inLatency=2, dualRingRRFlag=True, ejectCbusyEn=False, l1SwapEn=False, l2SwapEn=False,
        ha_special_routing=False,
        **itag,
    )
    ha_ch = (channel_section("req", maxSplitNum=2, outputBufferDepth=10, outLatency=1) +
             channel_section("rsp", maxSplitNum=2, outputBufferDepth=6, outLatency=2) +
             channel_section("snp", maxSplitNum=2, outputBufferDepth=10, outLatency=1) +
             channel_section("dat", maxSplitNum=1, outputBufferDepth=12, outLatency=2))
    write(cfg / "port_ha.toml", ha_common + ha_wrr + ha_ch)
    write(cfg / "port_ha_special_routing.toml",
          ha_common + ha_wrr +
          channel_section("req", maxSplitNum=2, outputBufferDepth=10, outLatency=1) +
          channel_section("rsp", maxSplitNum=2, outputBufferDepth=6, outLatency=2, ha_special_routing="true") +
          channel_section("snp", maxSplitNum=2, outputBufferDepth=10, outLatency=1) +
          channel_section("dat", maxSplitNum=1, outputBufferDepth=12, outLatency=2, ha_special_routing="true"))

    # topology.md section 7. maxSplitNum 2 and insertAfterRemoval satisfy TPortConfig
    # asserts for l1SwapDirection 2 / l1SwapEn.
    sllc_common = toml_base(
        insertAfterRemoval=True, shareBufferEn=True, maxSplitNum=2,
        singleSplitEn=False, doubleSplitEn=False,
        l1SwapEn=True, l1SwapDirection=2, l1SwapEnterByIngress=False, l1SwapExitByIngress=False,
        l1SwapEnterByOutBuffer=True, l1SwapOutBufferThLow=9, l1SwapOutBufferThHigh=11,
        l2SwapEn=True, l2SwapInOutTh=64, l2SwapDuration=42, ejectCbusyEn=False,
        **itag,
    )
    d2d_wrr = wrr(list(range(12, 28)))
    write(cfg / "port_sllc_d2d.toml", sllc_common + d2d_wrr +
          channel_section("req", shareBufferDepth=12, outputBufferDepth=9, sllc_special_routing="true") +
          channel_section("snp", shareBufferDepth=12, outputBufferDepth=9, sllc_special_routing="true") +
          channel_section("dat", shareBufferDepth=18, outputBufferDepth=11, sllc_special_routing="true"))
    write(cfg / "port_sllc_d2u.toml", sllc_common +
          channel_section("req", shareBufferDepth=12, outputBufferDepth=9) +
          channel_section("rsp", shareBufferDepth=12, outputBufferDepth=9) +
          channel_section("snp", shareBufferDepth=12, outputBufferDepth=9) +
          channel_section("dat", shareBufferDepth=18, outputBufferDepth=11))

    # topology.md section 8. Both split modes off.
    dio_wrr = wrr(list(range(0, 28, 2)))
    write(cfg / "port_3dio.toml", toml_base(
        insertAfterRemoval=insert_after_removal, itagThreshold=itag_threshold, shareBufferEn=True,
        singleSplitEn=False, doubleSplitEn=False, splitBufferDepth=0,
        inLatency=2, outLatency=2, dualRingRRFlag=True,
        ejectCbusyEn=False, bufCbusyEn=False, l1SwapEn=False, l2SwapEn=False,
        **itag,
    ) + dio_wrr +
        channel_section("req", shareBufferDepth=18, maxSplitNum=2, outputBufferDepth=9) +
        channel_section("rsp", shareBufferDepth=14, maxSplitNum=2, outputBufferDepth=9) +
        channel_section("snp", shareBufferDepth=18, maxSplitNum=2, outputBufferDepth=9) +
        channel_section("dat", shareBufferDepth=16, maxSplitNum=1, outputBufferDepth=14))

    # flowcontrol_setup.md 7.1. Non-dat channels keep the model default direction 2,
    # which requires maxSplitNum 2. The dat section sets the documented direction.
    changering = dict(
        insertAfterRemoval=True, shareBufferEn=False, singleSplitEn=True,
        outputBufferDepth=15, outLatency=4, inLatency=0, crdReadyTime=0,
        l1SwapEn=True, l1SwapDirection=2, maxSplitNum=2,
        l1SwapEnterByOutBuffer=True, l1SwapOutBufferThHigh=8, l1SwapOutBufferThLow=6,
        l2SwapEn=True, l2SwapInOutTh=64, l2SwapDuration=42,
        ejectCbusyEn=True, ejectCbusyWindowSize=64, bufCbusyEn=False,
    )
    write(cfg / "port_ChangeRing_cc.toml", toml_base(**changering) +
          channel_section("dat", l1SwapDirection=0, maxSplitNum=1))
    write(cfg / "port_ChangeRing_cw.toml", toml_base(**changering) +
          channel_section("dat", l1SwapDirection=1, maxSplitNum=1))


EXP_FC = {
    "rate": 112,
    "credit": 2,
    "window": 16,
    "timeout": 64,
    "spread": 3,
    "level": "8 16 24 32 40 48 56",
    "static_cs": "0x1fffff 0",
}


def flow_req_overlay(enabled: bool, table=None):
    table = table or FC
    return [
        "flowCtrl_En true" if enabled else "flowCtrl_En false",
        f"flowCtrl_Static_Rate {table['rate']}",
        f"flowCtrl_Credit {table['credit']}",
        f"flowCtrl_Static_CS {table['static_cs']}",
        f"flowCtrlLevel {table['level']}",
        f"flowCtrlWindow {table['window']}",
        f"flowCtrlTimeoutLine {table['timeout']}",
        f"flowCtrlSpreadCnt {table['spread']}",
    ]


def link_lines(n, latencies, weights):
    lines = []
    for i, (lat, weight) in enumerate(zip(latencies, weights)):
        nxt = (i + 1) % n
        lines.append(f"Link CS {i} 1 CS {nxt} 0 {lat} {weight}")
    # LEFT port is the destination port 0, so the ring sum is sum(latencies).
    if sum(latencies) % 2 or sum(latencies) >= 200:
        raise RuntimeError(f"ring latency sum {sum(latencies)} is not even and < 200")
    return lines


def even_sum(lats, lo, hi, frozen):
    if sum(lats) % 2 == 0:
        return lats
    for i in range(len(lats) - 1, -1, -1):
        if i in frozen:
            continue
        if lats[i] < hi:
            lats[i] += 1
            return lats
        if lats[i] > lo:
            lats[i] -= 1
            return lats
    raise RuntimeError("cannot make ring latency even without editing a documented link")


class Occupancy:
    def __init__(self):
        self.used = {}

    def take(self, ring, cs, side, owner):
        if cs < 0 or cs >= cs_num(ring):
            raise RuntimeError(f"{owner} CS {cs} outside ring {ring} ({cs_num(ring)})")
        key = (ring, cs, side)
        if key in self.used:
            raise RuntimeError(f"{owner} collides with {self.used[key]} at {key}")
        self.used[key] = owner
        return key

    def free(self, ring, side, lo=0, hi=None):
        hi = cs_num(ring) if hi is None else hi
        for cs in range(lo, hi):
            if (ring, cs, side) not in self.used:
                return cs
        return None

    def has_up(self, ring, cs):
        return (ring, cs, "UP") in self.used


def occupied_cs_from_manyring(text: str):
    """CS that already host a ConnectDev or ConnectPoint. U-turn CS cannot."""
    occupied = {}
    for line in text.splitlines():
        parts = line.split()
        if not parts:
            continue
        if parts[0] == "ConnectPoint" and len(parts) >= 6:
            occupied.setdefault(int(parts[1], 0), set()).add(int(parts[2], 0))
            occupied.setdefault(int(parts[4], 0), set()).add(int(parts[5], 0))
        elif parts[0] == "ConnectDev" and len(parts) >= 6:
            i = 3
            while i + 2 < len(parts):
                try:
                    ring = int(parts[i], 0)
                    cs = int(parts[i + 1], 0)
                    side = parts[i + 2]
                except ValueError:
                    break
                if side not in ("UP", "DOWN"):
                    break
                occupied.setdefault(ring, set()).add(cs)
                i += 3
    return occupied


def uturn_connect_line(n, occupied):
    free = [i for i in range(n) if i not in occupied]
    if not free:
        return None
    return "UturnConnect " + " ".join(f"CS {i}" for i in free)


# Top 3DIO candidates. Doc is ambiguous / incomplete: noc_setup.md:436 says
# no ConnectDev; topology.md:80 lists 0x50-0x57; noc_setup.md:137 says UP.
# The removed workaround hung 1x2 DOWN on AIC CS (old ASSUMPTIONS[9]).
# Do not silently pick — probe every complete 8-port candidate.
TOP_3DIO_PLACES = (
    "none",            # noc_setup.md:436 — TBridge.cpp:502 (dstPort missing)
    "aic_up_1x1",      # noc_setup.md:123-126 + :137 UP — TCrossStation.cpp:181 (AIC already UP)
    "aic_up_1x2",      # same, 1x2 — TCrossStation.cpp:181
    "coc_up_1x1",      # noc_setup.md:133-135 + :137 UP — TCrossStation.cpp:181 (COC already UP)
    "reserved_up_1x2", # noc_setup.md:90 CS 9/10/20; only 3 of 8 — TBridge.cpp:502
    "aic_down_1x1",    # opposite local on AIC CS (model-forced; :137 UP asserts)
    "aic_down_1x2",    # old workaround, still a candidate (not a silent default)
    "coc_down_1x1",    # opposite local on COC CS
    "coc_down_1x2",
    # Not in r2 audit / prior TOP_3DIO_CANDIDATES. Captain 18:21 CST:
    # reserved-CS 9/10/20 UP for 3 ports plus DOWN 1x2 for the rest.
    "rsv_up_plus_down",
)


def top_3dio_connects(place: str, dio_toml: str):
    """Return (lines, ports, note). Cite file:line for every CS used."""
    aic_cs = [0, 2, 4, 6, 8, 11, 13, 15]  # noc_setup.md:123-124
    coc_cs = [1, 3, 5, 7, 12, 14, 16, 18]  # noc_setup.md:133-134
    reserved = [9, 10, 20]  # noc_setup.md:90 RBIST/MN/DISP
    ports = list(range(0x50, 0x58))  # topology.md:80-94
    if place == "none":
        return [], [], "noc_setup.md:436 no ConnectDev"
    if place == "aic_up_1x1":
        lines = []
        for i, port in enumerate(ports):
            ring = 0 if i < 4 else 1
            cs = aic_cs[i % 4]  # ring0: CS 0,2,4,6; ring1: CS 0,2,4,6
            lines.append(connect_1x1("3DIO", port, ring, cs, "UP", dio_toml))
        return lines, ports, "noc_setup.md:123-124 AIC CS + :137 UP; 1x1 (4/ring)"
    if place == "aic_up_1x2":
        lines = [connect_1x2("3DIO", 0x50 + i, 0, cs, "UP", 1, cs, "UP", dio_toml)
                 for i, cs in enumerate(aic_cs)]
        return lines, ports, "noc_setup.md:123-124 AIC CS + :137 UP; 1x2 both rings"
    if place == "coc_up_1x1":
        lines = []
        for i, port in enumerate(ports):
            ring = 0 if i < 4 else 1
            cs = coc_cs[i % 4]
            lines.append(connect_1x1("3DIO", port, ring, cs, "UP", dio_toml))
        return lines, ports, "noc_setup.md:133-134 COC CS + :137 UP; 1x1 (4/ring)"
    if place == "reserved_up_1x2":
        lines = [connect_1x2("3DIO", 0x50 + i, 0, cs, "UP", 1, cs, "UP", dio_toml)
                 for i, cs in enumerate(reserved)]
        return lines, ports[:3], "noc_setup.md:90 CS 9/10/20 UP 1x2; only 3 of 8 ports"
    if place == "aic_down_1x1":
        lines = []
        for i, port in enumerate(ports):
            ring = 0 if i < 4 else 1
            cs = aic_cs[i % 4]
            lines.append(connect_1x1("3DIO", port, ring, cs, "DOWN", dio_toml))
        return lines, ports, "DOWN on AIC CS (TCrossStation.cpp:181 forbids second UP)"
    if place == "aic_down_1x2":
        lines = [connect_1x2("3DIO", 0x50 + i, 0, cs, "DOWN", 1, cs, "DOWN", dio_toml)
                 for i, cs in enumerate(aic_cs)]
        return lines, ports, "DOWN 1x2 on AIC CS (removed silent default; still a candidate)"
    if place == "coc_down_1x1":
        lines = []
        for i, port in enumerate(ports):
            ring = 0 if i < 4 else 1
            cs = coc_cs[i % 4]
            lines.append(connect_1x1("3DIO", port, ring, cs, "DOWN", dio_toml))
        return lines, ports, "DOWN on COC CS (TCrossStation.cpp:181 forbids second UP)"
    if place == "coc_down_1x2":
        lines = [connect_1x2("3DIO", 0x50 + i, 0, cs, "DOWN", 1, cs, "DOWN", dio_toml)
                 for i, cs in enumerate(coc_cs)]
        return lines, ports, "DOWN 1x2 on COC CS"
    if place == "rsv_up_plus_down":
        # Closest bootable reading of "reserved UP + DOWN for the rest".
        # reserved_up_1x2 alone is only 3 of 8 ports and crashes TBridge.cpp:502.
        # Reserved CS have no AIC/COC NI, so UP is free (TCrossStation.cpp:181).
        # AIC already occupies UP, so the remaining 5 ports hang DOWN 1x2.
        lines = [connect_1x2("3DIO", 0x50 + i, 0, cs, "UP", 1, cs, "UP", dio_toml)
                 for i, cs in enumerate(reserved)]
        lines += [connect_1x2("3DIO", 0x53 + i, 0, cs, "DOWN", 1, cs, "DOWN", dio_toml)
                  for i, cs in enumerate(aic_cs[:5])]
        return lines, ports, (
            "0x50-0x52 UP 1x2 on reserved CS 9/10/20 (noc_setup.md:90) + "
            "0x53-0x57 DOWN 1x2 on AIC CS 0,2,4,6,8 (noc_setup.md:123-124). "
            "Not in r2 audit; closest bootable reserved-UP + AIC-DOWN mix."
        )
    raise ValueError("unknown --top-3dio-place " + place)


def generate_top(out: Path, flow_req: bool, fc_table=None, dat_fc=False, itag=None, etag=None,
                 itag_threshold=64, uturn=False, leaf_tag=True, insert_after_removal=True,
                 dio_place="aic_up_1x1", top_link_latency=2):
    cfg = out / "parameter_AI_top" / "ring_cfg"
    write_port_tomls(cfg, itag, itag_threshold=itag_threshold,
                     insert_after_removal=insert_after_removal)
    fc_table = fc_table or FC
    aic = str(cfg / "port_aic.toml")
    coc = str(cfg / "port_coc.toml")
    dio = str(cfg / "port_3dio.toml")
    lines = [
        "sub_channel_cnt req 1 rsp 2 snp 1 dat 2",
        "ring_cnt 2",
        "Hring_cnt 2",
    ]
    aic_map = {
        0x0: (0, 0), 0x2: (0, 2), 0x4: (0, 4), 0x6: (0, 6), 0x8: (0, 8),
        0xa: (0, 11), 0xc: (0, 13), 0xe: (0, 15), 0x10: (0, 17), 0x12: (0, 19),
        0x1: (1, 0), 0x3: (1, 2), 0x5: (1, 4), 0x7: (1, 6), 0x9: (1, 8),
        0xb: (1, 11), 0xd: (1, 13), 0xf: (1, 15), 0x11: (1, 17), 0x13: (1, 19),
    }
    coc_map = {
        0x40: (0, 1), 0x42: (0, 3), 0x44: (0, 5), 0x46: (0, 7),
        0x48: (0, 12), 0x4a: (0, 14), 0x4c: (0, 16), 0x4e: (0, 18),
        0x41: (1, 1), 0x43: (1, 3), 0x45: (1, 5), 0x47: (1, 7),
        0x49: (1, 12), 0x4b: (1, 14), 0x4d: (1, 16), 0x4f: (1, 18),
    }
    for port, (ring, cs) in aic_map.items():
        lines.append(connect_1x1("AIC", port, ring, cs, "UP", aic))
    for port, (ring, cs) in coc_map.items():
        lines.append(connect_1x1("COC", port, ring, cs, "UP", coc))
    for g in range(8):
        lines.append(f"portIdGroup {g}  {hex_port(0x40 + 2 * g)} {hex_port(0x41 + 2 * g)}")
    dio_lines, dio_ports, dio_note = top_3dio_connects(dio_place, dio)
    lines.extend(dio_lines)
    write(cfg / "manyring.csv", "\n".join(lines))

    write(cfg / "Network_parameter_common.csv", "\n".join([
        "reservedChangeRingSlot false",
        "reservedChangeRingSlotNum 2",
        "justCcRingSlot true",
        "etagReserveCycle 10",
        "flowCtrl_En false",
    ]))
    lat = int(top_link_latency)
    if lat < 1 or lat > 3:
        raise ValueError("top link latency must be in noc_setup.md:103 range 1-3")
    lats = [lat] * TOP_CS
    weights = [1] * TOP_CS
    for a, b in ((9, 10), (10, 11), (20, 0)):
        weights[a] = 0
    # 21×1 = 21 is odd; TRingConfig.cpp:439 asserts even lap. even_sum
    # bumps the last unfrozen hop (CS20→0) from 1 to 2; sum becomes 22.
    lats = even_sum(lats, 1, 3, set())
    occupied_top = set(cs for _, cs in aic_map.values()) | set(cs for _, cs in coc_map.values())
    uturn_top = uturn_connect_line(TOP_CS, occupied_top) if uturn else None
    for ring in (0, 1):
        ring_body = [f"CS_NUM {TOP_CS}", f"Node_list  {node_list(TOP_CS)}", "Topology FullRing"]
        ring_body += link_lines(TOP_CS, lats, weights)
        if uturn_top:
            ring_body.append(uturn_top)
        write(cfg / f"Network_parameter{ring}.csv", "\n".join(ring_body))
        write(cfg / f"Network_parameter{ring}.csv_Req", "\n".join(flow_req_overlay(flow_req, fc_table)))
        # noc_setup.md 3.2 Dat leaf tags. Not a flow-control enable.
        # TRingConfig.cpp:481-487 defaults: empty sta lists, m_dyn_leaf_tag_en false.
        dat_lines = [
            "reservedChangeRingSlot true",
        ]
        if leaf_tag:
            dat_lines += [
                "sta_leaf_tag_cc_cs 0 2 4 6 8",
                "sta_leaf_tag_cw_cs 1 3 5 7 9",
                "dyn_leaf_tag_en true",
                "dyn_leaf_tag_monitor_window 100",
                "dyn_leaf_tag_th 80 90 95",
                "dyn_leaf_tag_num 1 2 3",
            ]
        else:
            dat_lines.append("dyn_leaf_tag_en false")
        if dat_fc:
            dat_lines += flow_req_overlay(True, fc_table)
        if etag:
            dat_lines += [
                "etagFcEn true",
                f"etagMaxReserveSlots {etag['slots']}",
                "etagFcLevel " + " ".join(str(v) for v in etag["levels"]),
            ]
            if etag.get("uarch"):
                dat_lines.append("etagUarch true")
        write(cfg / f"Network_parameter{ring}.csv_Dat", "\n".join(dat_lines))
    return {"aic": sorted(aic_map), "coc": sorted(coc_map), "3dio": dio_ports,
            "3dio_place": dio_place, "3dio_note": dio_note,
            "top_link_latency_requested": lat,
            "top_link_latency_written": list(lats),
            "top_lap": sum(lats),
            "flowCtrl_En_req": flow_req,
            "itag_threshold": itag_threshold,
            "leaf_tag": bool(leaf_tag),
            "uturn_connect": bool(uturn_top),
            "uturn_cs": [i for i in range(TOP_CS) if i not in occupied_top] if uturn else []}


REAL_BOTTOM_TOMLS = ("port_ha.toml", "port_ha_special_routing.toml", "port_3dio.toml",
                     "port_ChangeRing_cc.toml", "port_ChangeRing_cw.toml")


def copy_real_bottom_tomls(cfg: Path, itag=None, itag_threshold=64, insert_after_removal=True):
    device = ("port_ha.toml", "port_ha_special_routing.toml", "port_3dio.toml")
    for name in REAL_BOTTOM_TOMLS:
        text = (DOCS / name).read_text()
        if itag_threshold != 64:
            text = text.replace("itagThreshold = 64", f"itagThreshold = {itag_threshold}")
            text = text.replace("itagThreshold=64", f"itagThreshold={itag_threshold}")
        if not insert_after_removal and name in device:
            text = text.replace("insertAfterRemoval = true", "insertAfterRemoval = false")
            text = text.replace("insertAfterRemoval=true", "insertAfterRemoval=false")
        if itag and name != "port_ChangeRing_cc.toml" and name != "port_ChangeRing_cw.toml":
            def cell(v):
                if isinstance(v, bool):
                    return "true" if v else "false"
                return str(v)
            extra = "".join(f"{k} = {cell(v)}\n" for k, v in itag.items())
            text = text.replace("[common]\n", "[common]\n" + extra, 1)
        write(cfg / name, text)


def write_real_bottom_manyring(cfg: Path):
    src = (DOCS / "bottom_manyring.csv").read_text()
    text = src.replace("./parameter_AI_bottom/ring_cfg/", str(cfg) + "/")
    write(cfg / "manyring.csv", text)
    counts = {"ha": [], "3dio": [], "d2d": [], "d2u": [], "stars": []}
    cp_count = 0
    for line in src.splitlines():
        parts = line.split()
        if not parts:
            continue
        if parts[0] == "ConnectPoint":
            cp_count += 1
        elif parts[0] == "ConnectDev":
            key = {"HA": "ha", "3DIO": "3dio", "D2D_SLLC": "d2d", "D2U_SLLC": "d2u",
                   "STARS": "stars"}.get(parts[1])
            if key:
                counts[key].append(int(parts[2], 16))
    counts["connect_points"] = cp_count
    counts["source"] = "docs/bottom_manyring.csv"
    return counts


def generate_bottom(out: Path, itag=None, etag=None, itag_threshold=64, uturn=False,
                    insert_after_removal=True):
    cfg = out / "parameter_AI_bottom" / "ring_cfg"
    write_port_tomls(cfg, itag, itag_threshold=itag_threshold,
                     insert_after_removal=insert_after_removal)
    copy_real_bottom_tomls(cfg, itag, itag_threshold=itag_threshold,
                           insert_after_removal=insert_after_removal)
    stats = write_real_bottom_manyring(cfg)
    occupied = occupied_cs_from_manyring((cfg / "manyring.csv").read_text())
    uturn_rings = {}
    # noc_setup.md 4.2 common. No etagReserveCycle on the bottom die.
    write(cfg / "Network_parameter_common.csv",
          "reservedChangeRingSlot false\nreservedChangeRingSlotNum 2\nflowCtrl_En false\n")

    for ring in range(28):
        n = cs_num(ring)
        if ring == 0:
            lats = [3] * n
            weights = [6] * n
            frozen = {0, 1, 2, 24}
            lats[0], weights[0] = 3, 6
            lats[1], weights[1] = 4, 7
            lats[2], weights[2] = 3, 6
            lats[24], weights[24] = 3, 50
            if n > 13:
                weights[12] = 50
            lats = even_sum(lats, 2, 4, frozen)
        elif ring < 12:
            lats = [3] * n
            weights = [6] * n
            if n > 13:
                weights[12] = 50
            if n == 25:
                weights[24] = 50
            lats = even_sum(lats, 2, 4, set())
        else:
            lats = [4] * n
            weights = [8] * n
            lats = even_sum(lats, 1, 7, set())
        ring_lines = [f"CS_NUM {n}", f"Node_list  {node_list(n)}", "Topology FullRing"] + link_lines(n, lats, weights)
        if etag:
            ring_lines += [
                "etagFcEn true",
                f"etagMaxReserveSlots {etag['slots']}",
                "etagFcLevel " + " ".join(str(v) for v in etag["levels"]),
            ]
            if etag.get("uarch"):
                ring_lines.append("etagUarch true")
        if uturn:
            u = uturn_connect_line(n, occupied.get(ring, set()))
            if u:
                ring_lines.append(u)
                uturn_rings[ring] = [i for i in range(n) if i not in occupied.get(ring, set())]
        write(cfg / f"Network_parameter{ring}.csv", "\n".join(ring_lines))

    stats["itag_threshold"] = itag_threshold
    stats["uturn_connect"] = bool(uturn_rings)
    stats["uturn_cs"] = uturn_rings
    return stats


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=REPO / "artifacts/soc_sim/config")
    parser.add_argument("--flow-control", choices=("off", "on"), default="off")
    parser.add_argument("--fc-profile", choices=("hardware", "experiment_srcfc"), default="hardware")
    parser.add_argument("--itag-policy", choices=("fixed", "age", "deficit"), default="fixed")
    parser.add_argument("--itag-max-tags", type=int, default=1)
    parser.add_argument("--itag-age-boost", type=int, default=4)
    parser.add_argument("--itag-window", type=int, default=64)
    parser.add_argument("--etag-fc", action="store_true")
    parser.add_argument("--etag-max-slots", type=int, default=1)
    parser.add_argument("--itag-uarch", action="store_true")
    parser.add_argument("--itag-scope", choices=("all", "top", "bottom"), default="all",
                        help="dies whose port TOMLs get the i-tag policy")
    parser.add_argument("--etag-scope", choices=("all", "top", "bottom"), default="all",
                        help="dies whose ring parameters get e-tag flow control")
    parser.add_argument("--etag-uarch", action="store_true")
    parser.add_argument("--itag-threshold", type=int, default=64,
                        help="port TOML itagThreshold; library default / DV200 reference is 64")
    parser.add_argument("--uturn-connect", action="store_true",
                        help="write UturnConnect on CS with no ConnectDev/ConnectPoint")
    parser.add_argument("--leaf-tag", choices=("on", "off"), default="on",
                        help="top-die Dat sta/dyn leaf tags (noc_setup.md 3.2; default on)")
    parser.add_argument("--insert-after-removal", choices=("on", "off"), default="on",
                        help="device-port insertAfterRemoval (AIC/COC/HA/3DIO); SLLC/ChangeRing stay on")
    parser.add_argument("--top-3dio-place", choices=TOP_3DIO_PLACES, default="aic_up_1x1",
                        help="top 3DIO ConnectDev candidate (see TOP_3DIO_PLACES)")
    parser.add_argument("--top-link-latency", type=int, default=2,
                        help="top-die Link CS latency (noc_setup.md:103 range 1-3)")
    args = parser.parse_args()
    if args.itag_threshold < 1:
        parser.error("--itag-threshold must be >= 1")
    out = args.output.resolve()
    out.mkdir(parents=True, exist_ok=True)
    experiment = args.fc_profile == "experiment_srcfc"
    flow_req = args.flow_control == "on" or experiment
    fc_table = EXP_FC if experiment else FC
    itag = itag_kwargs(args.itag_policy, args.itag_max_tags, args.itag_age_boost, args.itag_window,
                       uarch=args.itag_uarch)
    etag = {"slots": args.etag_max_slots, "levels": [1, 2, 4, 8], "uarch": args.etag_uarch} if args.etag_fc else None
    top_etag = etag if args.etag_scope in ("all", "top") else None
    bot_etag = etag if args.etag_scope in ("all", "bottom") else None
    iar = args.insert_after_removal == "on"
    top = generate_top(out, flow_req, fc_table, experiment,
                       itag if args.itag_scope in ("all", "top") else {}, top_etag,
                       itag_threshold=args.itag_threshold, uturn=args.uturn_connect,
                       leaf_tag=args.leaf_tag == "on", insert_after_removal=iar,
                       dio_place=args.top_3dio_place,
                       top_link_latency=args.top_link_latency)
    bot = generate_bottom(out, itag if args.itag_scope in ("all", "bottom") else {}, bot_etag,
                          itag_threshold=args.itag_threshold, uturn=args.uturn_connect,
                          insert_after_removal=iar)
    record = {
        "source_documents": ["topology.md", "noc_setup.md", "flowcontrol_setup.md", "hardware_setup.md"],
        "assumptions": ASSUMPTIONS,
        "flow_control": args.flow_control,
        "fc_profile": args.fc_profile,
        "itag_policy": args.itag_policy,
        "itag_threshold": args.itag_threshold,
        "uturn_connect": args.uturn_connect,
        "leaf_tag": args.leaf_tag,
        "insert_after_removal": args.insert_after_removal,
        "itag_scope": args.itag_scope,
        "etag_scope": args.etag_scope,
        "etag_fc": args.etag_fc,
        "flowCtrl": fc_table,
        "flow_control_scope": {
            "top_req_rings": [0, 1] if flow_req else [],
            "top_dat_rings": [0, 1] if experiment else [],
            "bottom_req_rings": [],
            "bottom_dat_rings": [],
            "static_cs": FC["static_cs"],
        },
        "top": top,
        "bottom": bot,
        "clocks": {
            "top_noc_ghz": 2.5,
            "bottom_noc_ghz": 1.8,
            "aic_ghz": 1.5,
            "ha_ghz": 1.8,
            "mux_ghz": 2.5,
            "ha_clock_conflict": "hardware_setup.md 2.11 says 2.2; bottom TopologyAndIDMap says 1.8",
        },
        "conflicts": [
            "HA clock 1.8 vs 2.2",
            "AIC clock 1.5 vs 1.6 vs 1.65 vs 2.0; using 1.5",
            "AIC count 10x2 ports vs Core_num 24",
            "3DIO count: topology 8 and 48, noc_setup text says 64 and 16 per top",
            "beat 64 (top) vs 128 (bottom); using 64",
            "topology.md says 48 bottom 3DIO ports; real manyring/daw have 48 idx x 2 ports",
        ],
        "sub_channel_cnt": {"req": 1, "rsp": 2, "snp": 1, "dat": 2},
    }
    write(out / "assumptions.json", json.dumps(record, indent=2))
    print("Config ready: " + str(out), flush=True)
    print(f"bottom from {bot['source']}: connect points {bot['connect_points']} "
          f"HA {len(bot['ha'])} 3DIO {len(bot['3dio'])}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
