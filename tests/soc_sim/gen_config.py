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
    "Port encoding is die<<16|port, from topology.md examples such as 0x7010e.",
    "Each top die has 8 3DIO ports 0x50-0x57 (topology.md 2.3). Each bottom die has 48 ports 0x100-0x12f (topology.md 3.3). 0x130-0x15f is the extended range and is not attached.",
    "Mux links follow 3Dio_link_connect: bottom io k connects to top (1+k/8) io k%8, and bottom 7 uses top (8+k/8).",
    "noc_setup.md 7.2 says the top die has no 3DIO ConnectDev. connectDevice asserts if the port is missing, so 0x50-0x57 are hung 1x2 DOWN on AIC CS 0,2,4,6,8,11,13,15. Those CS already have an AIC UP port; a DOWN-only CS null-dereferences in TCsHighWay::tryLocalToWay.",
    "noc_setup.md lists 10 AIC x 2 ports. topology.md and hardware_setup.md say 24 AI cores per die but give no port table. The ConnectDev table is used.",
    "Bottom CS counts follow noc_setup.md 4.2. topology.md 5.1's '25 CS' is the ring-0 example; D2D samples at CS 32/36/37 do not fit a 25-CS ring.",
    "Documented placements are copied: 3DIO 0x100 on H0/H1 CS24 UP, 0x101 on V12/13 CS15 UP; HA 0x200 on V12/13 CS5, 0x201 on CS6, 0x25f on V26/27 CS19; STARS on V12/13 CS4; D2D even port at CS0 and odd port at the last CS of V ring 12+i/2; D2U 0x20/0x21/0x22 as written, including the DOWN port.",
    "Inference, remaining HA: port 0x200+i hangs 1x2 UP on V-ring pair 12+2*(i%8) at the lowest free CS >= 5.",
    "Inference, remaining 3DIO: one port on each unused H-ring pair at the highest common CS, then the rest round-robin onto V-ring pairs at the lowest free UP CS that is not 0 or the last CS.",
    "Inference, remaining D2U 0x23-0x29: 1x2 on the lowest free CS 16 or 18 of an adjacent V pair. DOWN is used only on a CS that already has UP.",
    "Inference, ConnectPoint: the four noc_setup.md samples are placed first. Then every V ring is linked to H rings 8, 9, 10 and 11, because noc_setup.md 5.5 and generateVringDetourRouter require those links. Every other H/V pair gets one connect point before any pair gets a second. 2-hop 3DIO to HA uses one mapped H ring, so a missing pair leaves m_isCanArrived false and TBridge asserts.",
    "Inference, link latency: ring 0 copies topology.md 5.1 (3/6, 4/7, 3/6, wrap 3/50). Other H links use latency 3 (mid of 2-4) and weight 6, with weight 50 on CS12-13 and on CS24-0 of 25-CS rings. V links use latency 4 and weight 8 (mids of 1-7 and 3-13) and no weight 50. Top links use latency 2; weight 0 on CS9-10, CS10-11, CS20-0 and 1 elsewhere. One unspecified H link is bumped by 1 when the LEFT-port sum would be odd, because TRingConfig asserts an even ring latency.",
    "3DIO split stays off (topology.md section 8): both singleSplitEn and doubleSplitEn are false, so share goes straight to the input head. AIC, COC, HA and SLLC set singleSplitEn false and doubleSplitEn true. With the model default (singleSplit, share buffer on) every accepted REQ stayed in the share buffer and highway occupancy stayed 0; the share buffer is forwarded only when doubleSplitEn is set.",
    "SLLC maxSplitNum is 2 because the documented l1SwapDirection is 2 and TPortConfig asserts that pair. insertAfterRemoval is set wherever l1SwapEn is true, for the same assert.",
    "HA partition 0 and 1 use topology.md 4.4. Partitions 2-15 round-robin the 8 links of the destination top. 3DioPortIdx is not applied: the reverted model has no per-flit ring pin and uses dualRingRR.",
    "Bottom-to-bottom D2D is not wired. topology.md does not list those links.",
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


def itag_kwargs(policy, max_tags, age_boost, window):
    code = {"fixed": 0, "age": 1, "deficit": 2}.get(policy, 0)
    if not code:
        return {}
    return {
        "itagPolicy": code,
        "itagMaxTags": max_tags,
        "itagAgeBoost": age_boost,
        "itagWindow": window,
    }


def write_port_tomls(cfg: Path, itag=None):
    itag = itag or {}
    # Share buffer is forwarded only when doubleSplitEn is set and singleSplitEn is off.
    write(cfg / "port_aic.toml", toml_base(
        insertAfterRemoval=True, itagThreshold=64, shareBufferEn=True,
        singleSplitEn=False, doubleSplitEn=True,
        inLatency=0, outLatency=1, ejectCbusyEn=False, l1SwapEn=False, l2SwapEn=False,
        **itag,
    ) + channel_section("req", shareBufferDepth=13, maxSplitNum=2, outputBufferDepth=9) +
        channel_section("rsp", shareBufferDepth=9, maxSplitNum=2, outputBufferDepth=9) +
        channel_section("snp", shareBufferDepth=13, maxSplitNum=2, outputBufferDepth=9) +
        channel_section("dat", shareBufferDepth=11, maxSplitNum=1, outputBufferDepth=14))

    write(cfg / "port_coc.toml", toml_base(
        insertAfterRemoval=True, shareBufferEn=True, broadcastSplitEn=True,
        singleSplitEn=False, doubleSplitEn=True,
        inLatency=1, outLatency=1, outputBufferDepth=8, ejectCbusyEn=False,
        l1SwapEn=False, l2SwapEn=False,
        **itag,
    ) + channel_section("req", shareBufferDepth=14, maxSplitNum=1) +
        channel_section("rsp", shareBufferDepth=14, maxSplitNum=2) +
        channel_section("snp", shareBufferDepth=14, maxSplitNum=1) +
        channel_section("dat", shareBufferDepth=22, maxSplitNum=1))

    ha_wrr = wrr([12, 14, 16, 18, 20, 22, 24, 26])
    ha_common = toml_base(
        insertAfterRemoval=True, shareBufferEn=True, shareBufferDepth=14,
        singleSplitEn=False, doubleSplitEn=True,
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
        singleSplitEn=False, doubleSplitEn=True,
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
        insertAfterRemoval=True, itagThreshold=64, shareBufferEn=True,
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


def generate_top(out: Path, flow_req: bool, fc_table=None, dat_fc=False, itag=None, etag=None):
    cfg = out / "parameter_AI_top" / "ring_cfg"
    write_port_tomls(cfg, itag)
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
    # Inference: DOWN on AIC CS so the CS is not DOWN-only. See ASSUMPTIONS.
    dio_cs = [0, 2, 4, 6, 8, 11, 13, 15]
    dio_ports = []
    for i, cs in enumerate(dio_cs):
        lines.append(connect_1x2("3DIO", 0x50 + i, 0, cs, "DOWN", 1, cs, "DOWN", dio))
        dio_ports.append(0x50 + i)
    write(cfg / "manyring.csv", "\n".join(lines))

    write(cfg / "Network_parameter_common.csv", "\n".join([
        "reservedChangeRingSlot false",
        "reservedChangeRingSlotNum 2",
        "justCcRingSlot true",
        "etagReserveCycle 10",
        "flowCtrl_En false",
    ]))
    lats = [2] * TOP_CS
    weights = [1] * TOP_CS
    for a, b in ((9, 10), (10, 11), (20, 0)):
        weights[a] = 0
    for ring in (0, 1):
        write(cfg / f"Network_parameter{ring}.csv",
              "\n".join([f"CS_NUM {TOP_CS}", f"Node_list  {node_list(TOP_CS)}", "Topology FullRing"] +
                        link_lines(TOP_CS, lats, weights)))
        write(cfg / f"Network_parameter{ring}.csv_Req", "\n".join(flow_req_overlay(flow_req, fc_table)))
        # noc_setup.md 3.2 Dat leaf tags. Not a flow-control enable.
        dat_lines = [
            "reservedChangeRingSlot true",
            "sta_leaf_tag_cc_cs 0 2 4 6 8",
            "sta_leaf_tag_cw_cs 1 3 5 7 9",
            "dyn_leaf_tag_en true",
            "dyn_leaf_tag_monitor_window 100",
            "dyn_leaf_tag_th 80 90 95",
            "dyn_leaf_tag_num 1 2 3",
        ]
        if dat_fc:
            dat_lines += flow_req_overlay(True, fc_table)
        if etag:
            dat_lines += [
                "etagFcEn true",
                f"etagMaxReserveSlots {etag['slots']}",
                "etagFcLevel " + " ".join(str(v) for v in etag["levels"]),
            ]
        write(cfg / f"Network_parameter{ring}.csv_Dat", "\n".join(dat_lines))
    return {"aic": sorted(aic_map), "coc": sorted(coc_map), "3dio": dio_ports,
            "flowCtrl_En_req": flow_req}


def generate_bottom(out: Path, itag=None, etag=None):
    cfg = out / "parameter_AI_bottom" / "ring_cfg"
    write_port_tomls(cfg, itag)
    ha = str(cfg / "port_ha.toml")
    ha_sp = str(cfg / "port_ha_special_routing.toml")
    d2d = str(cfg / "port_sllc_d2d.toml")
    d2u = str(cfg / "port_sllc_d2u.toml")
    dio = str(cfg / "port_3dio.toml")
    cc = str(cfg / "port_ChangeRing_cc.toml")
    cw = str(cfg / "port_ChangeRing_cw.toml")
    occ = Occupancy()
    lines = [
        "sub_channel_cnt req 1 rsp 2 snp 1 dat 2",
        "ring_cnt 28",
        "Hring_cnt 12",
        "routingStrategy1Hop 2",
        "routingStrategy2Hop 0",
        "swapMainRing 0 1 12 13",
        "aic3dioAllTgtEn 1",
    ]

    # Documented connect points, reserved before devices.
    documented_cp = [
        (0, 0, 12, 16, cc, cw),
        (0, 23, 12, 19, cw, cc),
        (0, 22, 14, 14, cc, cw),
        (0, 2, 14, 17, cw, cc),
    ]
    cp_count = 0
    pairs = {}

    def add_cp(h, hcs, v, vcs, src_cfg, dst_cfg, owner):
        nonlocal cp_count
        occ.take(h, hcs, "UP", owner)
        occ.take(v, vcs, "UP", owner)
        lines.append(
            f"ConnectPoint  {h}   {hcs}    UP    {v}  {vcs}  UP   {src_cfg} {dst_cfg}")
        pairs.setdefault((h, v), 0)
        pairs[(h, v)] += 1
        cp_count += 1

    for h, hcs, v, vcs, src_cfg, dst_cfg in documented_cp:
        add_cp(h, hcs, v, vcs, src_cfg, dst_cfg, "ConnectPoint-doc")

    def place_1x2(dev, port, r0, c0, s0, r1, c1, s1, toml, owner):
        occ.take(r0, c0, s0, owner)
        occ.take(r1, c1, s1, owner)
        lines.append(connect_1x2(dev, port, r0, c0, s0, r1, c1, s1, toml))

    def place_1x1(dev, port, ring, cs, side, toml, owner):
        occ.take(ring, cs, side, owner)
        lines.append(connect_1x1(dev, port, ring, cs, side, toml))

    # Documented devices first so inferred scans cannot take their slots.
    place_1x2("STARS", 0x280, 12, 4, "UP", 13, 4, "UP", ha, "STARS")
    ha_fixed = {
        0x200: (12, 5, 13, 5),
        0x201: (12, 6, 13, 6),
        0x25f: (26, 19, 27, 19),
    }
    for port, (v0, c0, v1, c1) in ha_fixed.items():
        toml = ha_sp if port in HA_SPECIAL else ha
        place_1x2("HA", port, v0, c0, "UP", v1, c1, "UP", toml, f"HA {hex_port(port)}")

    dio_fixed = {
        0x100: (0, 24, "UP", 1, 24, "UP"),
        0x101: (12, 15, "UP", 13, 15, "UP"),
    }
    for port, spec in dio_fixed.items():
        place_1x2("3DIO", port, *spec, dio, f"3DIO {hex_port(port)}")

    d2u_fixed = {
        0x20: (12, 18, "UP", 13, 18, "UP"),
        0x21: (13, 18, "DOWN", 14, 16, "UP"),
        0x22: (15, 16, "UP", 16, 16, "UP"),
    }
    for port, spec in d2u_fixed.items():
        place_1x2("D2U_SLLC", port, *spec, d2u, f"D2U {hex_port(port)}")

    # D2D: even CS0, odd last CS. Matches 0x00/0x01/0x02/0x1f.
    d2d_ports = []
    for i in range(32):
        ring = 12 + i // 2
        cs = 0 if i % 2 == 0 else cs_num(ring) - 1
        place_1x1("D2D_SLLC", i, ring, cs, "UP", d2d, f"D2D {hex_port(i)}")
        d2d_ports.append(i)
        if i % 2 == 0:
            lines.append(f"portIdGroup {i // 2}  {hex_port(i)} {hex_port(i + 1)}")

    d2u_ports = [0x20, 0x21, 0x22]

    ha_ports = []
    for i in range(96):
        port = 0x200 + i
        toml = ha_sp if port in HA_SPECIAL else ha
        if port in ha_fixed:
            ha_ports.append(port)
            continue
        pair = i % 8
        v0, v1 = 12 + 2 * pair, 13 + 2 * pair
        slot = None
        for cs in range(5, min(cs_num(v0), cs_num(v1))):
            if (v0, cs, "UP") not in occ.used and (v1, cs, "UP") not in occ.used:
                slot = cs
                break
        if slot is None:
            raise RuntimeError(f"no V slot for HA {hex_port(port)}")
        place_1x2("HA", port, v0, slot, "UP", v1, slot, "UP", toml, f"HA {hex_port(port)}")
        ha_ports.append(port)

    def find_d2u_slot():
        for pair in range(8):
            rings = (12 + 2 * pair, 13 + 2 * pair)
            for cs in (16, 18):
                for side in ("UP", "DOWN"):
                    if side == "DOWN" and not all(occ.has_up(r, cs) for r in rings):
                        continue
                    if all((r, cs, side) not in occ.used and cs < cs_num(r) for r in rings):
                        return rings[0], cs, side, rings[1], cs, side
        # Adjacent rings that are not a matched pair, still at CS 16/18.
        for r0 in range(12, 27):
            r1 = r0 + 1
            for cs in (16, 18):
                if cs >= cs_num(r0) or cs >= cs_num(r1):
                    continue
                if (r0, cs, "UP") not in occ.used and (r1, cs, "UP") not in occ.used:
                    return r0, cs, "UP", r1, cs, "UP"
        return None

    for port in range(0x23, 0x2a):
        slot = find_d2u_slot()
        if not slot:
            raise RuntimeError(f"no slot for D2U {hex_port(port)}")
        place_1x2("D2U_SLLC", port, *slot, d2u, f"D2U {hex_port(port)}")
        d2u_ports.append(port)

    dio_ports = [0x100, 0x101]
    h_pairs = [(0, 1), (2, 3), (4, 5), (6, 7), (8, 9), (10, 11)]
    h_used = {(0, 1)}
    pending_h = []
    for i in range(48):
        port = 0x100 + i
        if port in (0x100, 0x101):
            continue
        placed = False
        for pair in h_pairs:
            if pair in h_used:
                continue
            cs = min(cs_num(pair[0]), cs_num(pair[1])) - 1
            if (pair[0], cs, "UP") not in occ.used and (pair[1], cs, "UP") not in occ.used:
                place_1x2("3DIO", port, pair[0], cs, "UP", pair[1], cs, "UP", dio,
                          f"3DIO {hex_port(port)}")
                h_used.add(pair)
                dio_ports.append(port)
                placed = True
                break
        if not placed:
            pending_h.append(port)
    for n, port in enumerate(pending_h):
        placed = False
        for hop in range(8):
            pair = (n + hop) % 8
            v0, v1 = 12 + 2 * pair, 13 + 2 * pair
            for cs in range(1, min(cs_num(v0), cs_num(v1)) - 1):
                if (v0, cs, "UP") not in occ.used and (v1, cs, "UP") not in occ.used:
                    place_1x2("3DIO", port, v0, cs, "UP", v1, cs, "UP", dio,
                              f"3DIO {hex_port(port)}")
                    dio_ports.append(port)
                    placed = True
                    break
            if placed:
                break
        if not placed:
            raise RuntimeError(f"no slot for 3DIO {hex_port(port)}")

    # noc_setup.md 5.5: V-ring detour asserts a link from every V ring to H 8/9/10/11.
    missing_detour = []
    for v in range(12, 28):
        for h in (8, 9, 10, 11):
            if pairs.get((h, v), 0):
                continue
            hcs = occ.free(h, "UP")
            vcs = occ.free(v, "UP")
            if hcs is None or vcs is None:
                missing_detour.append((h, v))
                continue
            src_cfg, dst_cfg = (cc, cw) if (h + v) % 2 == 0 else (cw, cc)
            add_cp(h, hcs, v, vcs, src_cfg, dst_cfg, "ConnectPoint-detour")
    if missing_detour:
        raise RuntimeError("no slot for detour ConnectPoint " + str(missing_detour[:8]))

    # One ConnectPoint on every H/V pair. 2-hop 3DIO↔HA routing uses one
    # specific H ring, so a missing pair makes TBridge assert m_isCanArrived.
    # A second point is placed only after every pair has the first.
    missing_pair = []
    for h in range(12):
        for v in range(12, 28):
            if pairs.get((h, v), 0):
                continue
            hcs = occ.free(h, "UP")
            vcs = occ.free(v, "UP")
            if hcs is None or vcs is None:
                missing_pair.append((h, v, hcs, vcs))
                continue
            src_cfg, dst_cfg = (cc, cw) if (h + v) % 2 == 0 else (cw, cc)
            add_cp(h, hcs, v, vcs, src_cfg, dst_cfg, "ConnectPoint-inferred")
    if missing_pair:
        raise RuntimeError("no slot for H/V ConnectPoint " + str(missing_pair[:8]))
    for h in range(12):
        for v in range(12, 28):
            if pairs.get((h, v), 0) >= 2:
                continue
            hcs = occ.free(h, "UP")
            vcs = occ.free(v, "UP")
            if hcs is None:
                break
            if vcs is None:
                continue
            src_cfg, dst_cfg = (cw, cc) if pairs.get((h, v), 0) % 2 == 0 else (cc, cw)
            add_cp(h, hcs, v, vcs, src_cfg, dst_cfg, "ConnectPoint-second")

    # A DOWN port on a CS with no UP crashes tryLocalToWay.
    down_only = []
    seen_cs = {(ring, cs) for ring, cs, _side in occ.used}
    for ring, cs in seen_cs:
        if (ring, cs, "DOWN") in occ.used and (ring, cs, "UP") not in occ.used:
            down_only.append((ring, cs, occ.used[(ring, cs, "DOWN")]))
    if down_only:
        raise RuntimeError("DOWN-only CS: " + "; ".join(str(x) for x in down_only[:6]))

    write(cfg / "manyring.csv", "\n".join(lines))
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
        write(cfg / f"Network_parameter{ring}.csv", "\n".join(ring_lines))

    covered = sum(1 for v in pairs.values() if v)
    return {
        "ha": ha_ports,
        "3dio": dio_ports,
        "d2d": d2d_ports,
        "d2u": d2u_ports,
        "stars": [0x280],
        "connect_points": cp_count,
        "hv_pairs_linked": covered,
        "hv_pairs_total": 12 * 16,
        "hv_pairs_with_two": sum(1 for v in pairs.values() if v >= 2),
    }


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
    args = parser.parse_args()
    out = args.output.resolve()
    out.mkdir(parents=True, exist_ok=True)
    experiment = args.fc_profile == "experiment_srcfc"
    flow_req = args.flow_control == "on" or experiment
    fc_table = EXP_FC if experiment else FC
    itag = itag_kwargs(args.itag_policy, args.itag_max_tags, args.itag_age_boost, args.itag_window)
    etag = {"slots": args.etag_max_slots, "levels": [1, 2, 4, 8]} if args.etag_fc else None
    top = generate_top(out, flow_req, fc_table, experiment, itag, etag)
    bot = generate_bottom(out, itag, etag)
    record = {
        "source_documents": ["topology.md", "noc_setup.md", "flowcontrol_setup.md", "hardware_setup.md"],
        "assumptions": ASSUMPTIONS,
        "flow_control": args.flow_control,
        "fc_profile": args.fc_profile,
        "itag_policy": args.itag_policy,
        "etag_fc": args.etag_fc,
        "flowCtrl": fc_table,
        "flow_control_scope": {
            "top_req_rings": [0, 1] if flow_req else [],
            "top_dat_rings": [],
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
            "HA partition to 3DIO map only for partitions 0 and 1",
        ],
        "sub_channel_cnt": {"req": 1, "rsp": 2, "snp": 1, "dat": 2},
    }
    write(out / "assumptions.json", json.dumps(record, indent=2))
    print("Config ready: " + str(out), flush=True)
    print(f"connect points {bot['connect_points']} "
          f"pairs {bot['hv_pairs_linked']}/{bot['hv_pairs_total']} "
          f"two {bot['hv_pairs_with_two']}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
