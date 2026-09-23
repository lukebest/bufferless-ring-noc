#!/usr/bin/env python3
"""Rebuild DV200 12-top-2-bot ring_cfg trees from noc_setup.md / flowcontrol_setup.md."""
import argparse
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]

TOP_CS = 21
H_CS = {0: 25, 1: 25, 2: 24, 3: 24, 4: 25, 5: 25, 6: 24, 7: 24, 8: 24, 9: 24, 10: 25, 11: 25}
V_CS = {12: 37, 13: 37, **{r: 33 for r in range(14, 26)}, 26: 38, 27: 38}
HA_SPECIAL = {0x205, 0x211, 0x21d, 0x229, 0x23b, 0x247, 0x253, 0x25f}
TOP_3DIO_COUNT = 5
TOPS_PER_BOTTOM = 6

ASSUMPTIONS = [
    "Configuration trees are reconstructed from noc_setup.md and flowcontrol_setup.md, not copied from export_dv200_12top_2bot.",
    "Document claims 16 V-ring 3DIO per top die (12*16=192) but only 64 3DIO ports per bottom (2*64=128). Reconstruction uses 5 3DIO per top die (12*5=60) plus leftover bottom 3DIO unused.",
    "Each bottom die serves 6 top dies: bottom 0 serves tops 0-5, bottom 1 serves tops 6-11.",
    "ConnectPoint: every H ring 0-11 connects to every V ring 12-27 so 2-hop and detour H 8/9/10/11 cannot assert-fail.",
    "H-ring ConnectPoint CS = V-12; V-ring ConnectPoint CS = H-id. Ports are UP.",
    "Top-die 3DIO (0x100-0x104) hang as 1x2 DOWN on CS 0/2/4/6/8 that already have AIC UP, because TCsHighWay::tryLocalToWay null-derefs a DOWN-only CS.",
    "HA 0x200-0x25f are 1x2 on adjacent V rings, 6 HA per V-ring pair. CS 12-17 on v0 and 18-23 on v1 so they miss ConnectPoint UP slots (H 0-15, V 0-11) and do not share a CS.",
    "D2D 0x00-0x1f: two ports per V ring at CS0 and last CS, 1x1.",
    "D2U 0x20-0x29: 1x2 on adjacent V rings at CS 16/18.",
    "Link rows after Topology FullRing only override latency/weighted_latency of existing neighbors. LEFT-port latency sum per ring is forced even because TRingConfig asserts m_oneCycleLatency % 2 == 0.",
    "Source-side flowCtrl_En is false by default; --flow-control req writes Req overlays, dat writes Dat overlays, req_dat writes both.",
    "Default Dat FC is rate 112 / credit 2 / spread 3 / window 16 / timeout 64: the write-grid best makespan (5297 ns, finish spread 3584 ns). Hardware defaults remain 72 / 4 / 8 / 64 / 128.",
    "Receiver-driven DBID and deficit flow control live in tests/soc_sim only. src/*.cpp and include/*.h stay provenance-locked; deficit overwrites AIC or HA Dat token buckets before ring->work().",
    "Bottom-die Dat source FC is written when --flow-control is dat or req_dat so HA-injected read data can bind the token gate. Read-side DBID is local return admission at HA, not a CHI DBID handshake.",
    "flowCtrl_Static_CS is (1<<cs_num)-1 on UP and DOWN so every CS participates when flow control is on (hardware bitmap is 0x55555 even CS only).",
    "Single-die COC L1.5 runs omit top-die 3DIO ConnectDev (--top-3dio off) so each CS has one UP NI and per-CS counters map 1:1 to AIC/COC ports.",
    "AIC/COC TBridge freqDivision is 1 in the harness so inject can exceed the 0.5625 flit/cycle token refill (rate 72/128) and source-side FC can bind.",
    "Single-die COC L1.5 runs disable Dat reservedChangeRingSlot / sta_leaf_tag / dyn_leaf_tag. Those reserved slots sit on AIC CS (0/2/4/6/8) and were observed to pin write DAT in NI share buffers with valid_hw=0.",
    "Top-facing bottom 3DIO 0x100-0x11d hang as 1x2 DOWN on the same V-ring CS as HA UP so HA→3DIO return is 0-hop; leftover 3DIO stay on H/V UP.",
    "shareBufferEn with singleSplitEn leaves flits in share (inputBufferFlow only drains share when doubleSplitEn). Reconstruction uses share+doubleSplit on AIC/HA/3DIO including the 8 ha_special_routing ports so inject can reach the highway.",
    "TBridge.cpp:393 binds a null flit_addr for device-injected RSP/DAT (original UB under UBSan). Closed-loop return uses SNP on the Mux3dio sideband after HA receives REQ on the NoC.",
    "Device-injected SNP from HA onto the bottom V ring was observed to remain on the highway (no 3DIO eject) within the reconstructed ConnectPoint/ChangeRing layout; reverse hop is therefore abstracted at Mux3dio.",
]


def write(path: Path, text: str):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text if text.endswith("\n") else text + "\n")


def hex_port(port):
    return f"0x{port:x}"


def connect_1x1(dev, port, ring, cs, side, toml):
    triples = " ".join(f"{ring} {cs} {side}" for _ in range(4))
    return f"ConnectDev {dev} {hex_port(port)} {triples} {toml}"


def connect_1x2(dev, port, r0, c0, s0, r1, c1, s1, toml):
    a = " ".join(f"{r0} {c0} {s0}" for _ in range(4))
    b = " ".join(f"{r1} {c1} {s1}" for _ in range(4))
    return f"ConnectDev {dev} {hex_port(port)} {a} {b} {toml}"


def node_list(n):
    return " ".join(str(i) for i in range(n))


def link_overrides(n, period=3, weight_hot=None):
    # TRingConfig sums LEFT-port latencies and asserts the ring total is even and < 200.
    lines = []
    weight_hot = set(weight_hot or [])
    lats = [1 + (i % period) % 2 for i in range(n)]  # 1 or 2
    if sum(lats) % 2:
        lats[-1] = 2 if lats[-1] == 1 else 1
    for i, lat in enumerate(lats):
        nxt = (i + 1) % n
        weight = 50 if ((i, nxt) in weight_hot or (nxt, i) in weight_hot) else lat
        lines.append(f"Link CS {i} 1 CS {nxt} 0 {lat} {weight}")
    return lines


def toml_base(**kwargs):
    rows = ["# Reconstructed port TOML from noc_setup.md / flowcontrol_setup.md.", "[common]"]
    for key, value in kwargs.items():
        if isinstance(value, bool):
            rows.append(f"{key} = {'true' if value else 'false'}")
        elif isinstance(value, float):
            rows.append(f"{key} = {value}")
        elif isinstance(value, str):
            rows.append(f"{key} = {value}")
        else:
            rows.append(f"{key} = {value}")
    return "\n".join(rows) + "\n"


def channel_section(name, **kwargs):
    rows = [f"[{name}]"]
    for key, value in kwargs.items():
        rows.append(f"{key} = {value}")
    return "\n".join(rows) + "\n"


def stamp_itag(out: Path, policy: str, max_tags: int, age_boost: int, window: int, thr_min: int):
    if policy == "fixed":
        return
    code = {"age": 1, "deficit": 2}[policy]
    block = (
        f"itagPolicy = {code}\nitagMaxTags = {max_tags}\n"
        f"itagAgeBoost = {age_boost}\nitagWindow = {window}\nitagThrMin = {thr_min}\n"
    )
    for path in out.rglob("port_*.toml"):
        text = path.read_text()
        path.write_text(text.replace("[common]\n", "[common]\n" + block, 1))


def stamp_etag(out: Path, enabled: bool, slots: int, level: str):
    if not enabled:
        return
    extra = f"\netagFcEn true\netagMaxReserveSlots {slots}\netagFcWindow 64\netagFcLevel {level}\n"
    for path in out.rglob("Network_parameter_common.csv"):
        path.write_text(path.read_text().rstrip() + extra)


def write_port_tomls(cfg: Path, flow_on: bool, itag_threshold: int = 100):
    write(cfg / "port_aic.toml", toml_base(
        insertAfterRemoval=True, itagThreshold=64, shareBufferEn=True, singleSplitEn=False, doubleSplitEn=True,
        inLatency=0, outLatency=1, ejectCbusyEn=False, l1SwapEn=False, l2SwapEn=False,
    ) + channel_section("req", shareBufferDepth=13, maxSplitNum=2, outputBufferDepth=9) +
        channel_section("rsp", shareBufferDepth=9, maxSplitNum=2, outputBufferDepth=9) +
        channel_section("snp", shareBufferDepth=13, maxSplitNum=2, outputBufferDepth=9) +
        channel_section("dat", shareBufferDepth=11, maxSplitNum=2, outputBufferDepth=14))

    write(cfg / "port_coc.toml", toml_base(
        insertAfterRemoval=True, shareBufferEn=True, singleSplitEn=False, doubleSplitEn=True, broadcastSplitEn=True,
        inLatency=1, outLatency=1, outputBufferDepth=8, ejectCbusyEn=False, l1SwapEn=False, l2SwapEn=False,
    ) + channel_section("req", shareBufferDepth=14, maxSplitNum=2) +
        channel_section("rsp", shareBufferDepth=14, maxSplitNum=2) +
        channel_section("snp", shareBufferDepth=14, maxSplitNum=2) +
        channel_section("dat", shareBufferDepth=22, maxSplitNum=2))

    write(cfg / "port_ha.toml", toml_base(
        insertAfterRemoval=True, shareBufferEn=True, shareBufferDepth=14, singleSplitEn=False, doubleSplitEn=True,
        inLatency=2, dualRingRRFlag=True, ejectCbusyEn=False, l1SwapEn=False, l2SwapEn=False,
        ha_special_routing=False, itagThreshold=itag_threshold,
    ) + channel_section("req", maxSplitNum=2, outputBufferDepth=10, outLatency=1) +
        channel_section("rsp", maxSplitNum=2, outputBufferDepth=6, outLatency=2) +
        channel_section("snp", maxSplitNum=2, outputBufferDepth=10, outLatency=1) +
        channel_section("dat", maxSplitNum=2, outputBufferDepth=12, outLatency=2))

    write(cfg / "port_ha_special_routing.toml", toml_base(
        insertAfterRemoval=True, shareBufferEn=True, shareBufferDepth=14, singleSplitEn=False, doubleSplitEn=True,
        inLatency=2, dualRingRRFlag=True, ejectCbusyEn=False, l1SwapEn=False, l2SwapEn=False,
        ha_special_routing=False, itagThreshold=itag_threshold,
    ) + channel_section("req", maxSplitNum=2, outputBufferDepth=10, outLatency=1) +
        channel_section("rsp", maxSplitNum=2, outputBufferDepth=6, outLatency=2, ha_special_routing="true") +
        channel_section("snp", maxSplitNum=2, outputBufferDepth=10, outLatency=1) +
        channel_section("dat", maxSplitNum=2, outputBufferDepth=12, outLatency=2, ha_special_routing="true"))

    sllc = toml_base(
        insertAfterRemoval=True, shareBufferEn=True, singleSplitEn=False, doubleSplitEn=True, maxSplitNum=2,
        l1SwapEn=True, l1SwapDirection=2, l1SwapEnterByIngress=False, l1SwapExitByIngress=False,
        l1SwapEnterByOutBuffer=True, l1SwapOutBufferThLow=9, l1SwapOutBufferThHigh=11,
        l2SwapEn=True, l2SwapInOutTh=64, l2SwapDuration=42, ejectCbusyEn=False,
    )
    write(cfg / "port_sllc_d2d.toml", sllc + channel_section("req", sllc_special_routing="true") +
          channel_section("snp", sllc_special_routing="true") +
          channel_section("dat", sllc_special_routing="true") +
          channel_section("rsp", sllc_special_routing="false"))
    write(cfg / "port_sllc_d2u.toml", sllc)

    write(cfg / "port_3dio.toml", toml_base(
        insertAfterRemoval=True, shareBufferEn=True, singleSplitEn=False, doubleSplitEn=True, dualRingRRFlag=True,
        inLatency=2, outLatency=2, ejectCbusyEn=False, bufCbusyEn=False, l1SwapEn=False, l2SwapEn=False,
        itagThreshold=itag_threshold,
    ) + channel_section("req", shareBufferDepth=18, maxSplitNum=2, outputBufferDepth=9) +
        channel_section("rsp", shareBufferDepth=14, maxSplitNum=2, outputBufferDepth=9) +
        channel_section("snp", shareBufferDepth=18, maxSplitNum=2, outputBufferDepth=9) +
        channel_section("dat", shareBufferDepth=16, maxSplitNum=2, outputBufferDepth=14))

    changering = dict(
        insertAfterRemoval=True, shareBufferEn=False, singleSplitEn=True, outputBufferDepth=15,
        outLatency=4, inLatency=0, crdReadyTime=0, l1SwapEn=True, l1SwapEnterByOutBuffer=True,
        l1SwapOutBufferThHigh=8, l1SwapOutBufferThLow=6, l2SwapEn=True, l2SwapInOutTh=64,
        l2SwapDuration=42, ejectCbusyEn=True, ejectCbusyWindowSize=64, bufCbusyEn=False,
        itagThreshold=itag_threshold,
    )
    write(cfg / "port_ChangeRing_cc.toml", toml_base(**changering, l1SwapDirection=0) +
          channel_section("dat", l1SwapDirection=0))
    write(cfg / "port_ChangeRing_cw.toml", toml_base(**changering, l1SwapDirection=1) +
          channel_section("dat", l1SwapDirection=1))


def static_cs_mask(cs_num: int) -> str:
    mask = (1 << cs_num) - 1
    return f"0x{mask:x}"


DEFAULT_FC = {
    "rate": 112,
    "credit": 2,
    "window": 16,
    "timeout": 64,
    "spread": 3,
    "level": "8 16 24 32 40 48 56",
}


def merge_fc(fc=None):
    out = dict(DEFAULT_FC)
    if fc:
        for key, value in fc.items():
            if value is not None and key in out:
                out[key] = value
    return out


def flow_req_overlay(flow_on: bool, cs_num: int, fc=None):
    p = merge_fc(fc)
    mask = static_cs_mask(cs_num)
    return [
        "flowCtrl_En true" if flow_on else "flowCtrl_En false",
        f"flowCtrl_Static_Rate {p['rate']}",
        f"flowCtrl_Credit {p['credit']}",
        f"flowCtrl_Static_CS {mask} {mask}",
        f"flowCtrlLevel {p['level']}",
        f"flowCtrlWindow {p['window']}",
        f"flowCtrlTimeoutLine {p['timeout']}",
        f"flowCtrlSpreadCnt {p['spread']}",
    ]


def write_ring_csv(path: Path, cs_num: int, extra=None, links=None):
    rows = [f"CS_NUM {cs_num}", f"Node_list  {node_list(cs_num)}", "Topology FullRing"]
    if links:
        rows.extend(links)
    if extra:
        rows.extend(extra)
    write(path, "\n".join(rows))


def generate_top(out: Path, flow_req: bool, flow_dat: bool, top_3dio: bool, fc=None,
                 etag_reserve_cycle: int = 10, itag_threshold: int = 100):
    cfg = out / "parameter_AI_top" / "ring_cfg"
    write_port_tomls(cfg, flow_req, itag_threshold)
    aic = str(cfg / "port_aic.toml")
    coc = str(cfg / "port_coc.toml")
    dio = str(cfg / "port_3dio.toml")
    lines = [
        "sub_channel_cnt req 1 rsp 2 snp 1 dat 2",
        "ring_cnt 2",
        "Hring_cnt 2",
        "dmt_swap_tgt01_optimization 0",
        "dmt_split_at_ringBridge_optimization 0",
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
    dio_ports = []
    if top_3dio:
        # DOWN on CS that already have AIC UP so the CS is never DOWN-only
        # (TCsHighWay::tryLocalToWay null-deref when UP is missing).
        top_3dio_cs = [0, 2, 4, 6, 8]
        for i, cs in enumerate(top_3dio_cs):
            lines.append(connect_1x2("3DIO", 0x100 + i, 0, cs, "DOWN", 1, cs, "DOWN", dio))
            dio_ports.append(0x100 + i)
    write(cfg / "manyring.csv", "\n".join(lines))

    p = merge_fc(fc)
    common = [
        "reservedChangeRingSlot false",
        "reservedChangeRingSlotNum 2",
        "justCcRingSlot true",
        f"etagReserveCycle {etag_reserve_cycle}",
        "flowCtrl_En false",
        f"flowCtrlWindow {p['window']}",
        f"flowCtrlTimeoutLine {p['timeout']}",
        f"flowCtrlSpreadCnt {p['spread']}",
        f"flowCtrl_Static_Rate {p['rate']}",
        f"flowCtrl_Credit {p['credit']}",
        f"flowCtrlLevel {p['level']}",
    ]
    write(cfg / "Network_parameter_common.csv", "\n".join(common))
    hot = {(9, 10), (10, 11), (20, 0)}
    for ring in (0, 1):
        write_ring_csv(cfg / f"Network_parameter{ring}.csv", TOP_CS, links=link_overrides(TOP_CS, 3, hot))
        write(cfg / f"Network_parameter{ring}.csv_Req", "\n".join(flow_req_overlay(flow_req, TOP_CS, fc)))
        if top_3dio:
            dat = ["reservedChangeRingSlot true",
                   "sta_leaf_tag_cc_cs 0 2 4 6 8",
                   "sta_leaf_tag_cw_cs 1 3 5 7 9",
                   "dyn_leaf_tag_en true",
                   "dyn_leaf_tag_monitor_window 100",
                   "dyn_leaf_tag_th 80 90 95",
                   "dyn_leaf_tag_num 1 2 3"]
        else:
            dat = ["reservedChangeRingSlot false",
                   "dyn_leaf_tag_en false"]
        if flow_dat:
            dat.extend(flow_req_overlay(True, TOP_CS, fc))
        write(cfg / f"Network_parameter{ring}.csv_Dat", "\n".join(dat))
    return {
        "die": "top",
        "ring_cnt": 2,
        "Hring_cnt": 2,
        "cs_num": TOP_CS,
        "aic": sorted(aic_map),
        "coc": sorted(coc_map),
        "3dio": dio_ports,
        "flowCtrl_En_req": flow_req,
        "flowCtrl_En_dat": flow_dat,
        "flowCtrl_En": flow_req or flow_dat,
        "flowCtrl": merge_fc(fc),
    }


def top_facing_dio_slots():
    """30 unique (pair, slot) so each top's 5 3DIO spread across disjoint V pairs."""
    slots = []
    seen = set()
    for i in range(30):
        top, local = i // 5, i % 5
        pair, slot = (top + local * 3) % 8, (top + local) % 4
        if (pair, slot) in seen:
            found = False
            for slot_try in range(4):
                for pair_try in range(8):
                    if (pair_try, slot_try) not in seen:
                        pair, slot = pair_try, slot_try
                        found = True
                        break
                if found:
                    break
        seen.add((pair, slot))
        slots.append((pair, slot))
    return slots


def generate_bottom(out: Path, flow_req: bool, flow_dat: bool = False, fc=None,
                    etag_reserve_cycle: int = 10, itag_threshold: int = 100,
                    reserved_slots: str = "off", reserved_slot_num: int = 1):
    cfg = out / "parameter_AI_bottom" / "ring_cfg"
    write_port_tomls(cfg, False, itag_threshold)
    ha = str(cfg / "port_ha.toml")
    ha_sp = str(cfg / "port_ha_special_routing.toml")
    d2d = str(cfg / "port_sllc_d2d.toml")
    d2u = str(cfg / "port_sllc_d2u.toml")
    dio = str(cfg / "port_3dio.toml")
    cc = str(cfg / "port_ChangeRing_cc.toml")
    cw = str(cfg / "port_ChangeRing_cw.toml")

    lines = [
        "sub_channel_cnt req 1 rsp 2 snp 1 dat 2",
        "ring_cnt 28",
        "Hring_cnt 12",
        "routingStrategy1Hop 2",
        "routingStrategy2Hop 0",
        "swapMainRing 0 1 12 13",
        "aic3dioAllTgtEn 1",
        "dmt_swap_tgt01_optimization 0",
        "dmt_split_at_ringBridge_optimization 0",
    ]
    hv = []
    for h in range(12):
        for v in range(12, 28):
            h_cs = (v - 12) % H_CS[h]
            v_cs = h % V_CS[v]
            src_cfg, dst_cfg = (cc, cw) if (h + v) % 2 == 0 else (cw, cc)
            lines.append(f"ConnectPoint  {h}   {h_cs}    UP    {v}  {v_cs}  UP   {src_cfg} {dst_cfg}")
            hv.append({"h": h, "h_cs": h_cs, "v": v, "v_cs": v_cs})

    # ConnectPoint occupies H CS 0-15 UP and V CS 0-11 UP. Devices stay off those slots.
    for i in range(32):
        v = 12 + i // 2
        cs = 24 if i % 2 == 0 else V_CS[v] - 1
        lines.append(connect_1x1("D2D_SLLC", i, v, cs, "UP", d2d))
        if i % 2 == 0:
            lines.append(f"portIdGroup {i // 2}  {hex_port(i)} {hex_port(i + 1)}")

    d2u_pairs = [(12, 13), (13, 14), (15, 16), (17, 18), (19, 20),
                 (21, 22), (23, 24), (25, 26), (26, 27), (14, 15)]
    for i, (r0, r1) in enumerate(d2u_pairs):
        lines.append(connect_1x2("D2U_SLLC", 0x20 + i, r0, 25, "UP", r1, 26, "UP", d2u))

    ha_ports = []
    for i in range(96):
        pair = i // 6
        slot = i % 6
        v0 = 12 + (pair % 16)
        v1 = 12 + ((pair + 1) % 16)
        cs0 = 12 + slot
        cs1 = 18 + slot
        port = 0x200 + i
        toml = ha_sp if port in HA_SPECIAL else ha
        lines.append(connect_1x2("HA", port, v0, cs0, "UP", v1, cs1, "UP", toml))
        ha_ports.append(port)

    dio_ports = []
    dio_slots = top_facing_dio_slots()
    for i in range(64):
        if i < 30:
            pair, slot = dio_slots[i]
            v0 = 12 + 2 * pair
            v1 = v0 + 1
            cs = 12 + slot
            lines.append(connect_1x2("3DIO", 0x100 + i, v0, cs, "DOWN", v1, cs, "DOWN", dio))
        elif i < 32:
            h0 = (2 * (i % 6)) % 12
            h1 = (h0 + 1) % 12
            cs = 16 + (i // 6)
            lines.append(connect_1x2("3DIO", 0x100 + i, h0, cs, "UP", h1, cs, "UP", dio))
        else:
            k = i - 32
            v0 = 12 + (k % 16)
            v1 = 12 + ((k + 1) % 16)
            cs = 27 + (k % 2) + 2 * (k // 16)
            lines.append(connect_1x2("3DIO", 0x100 + i, v0, cs, "UP", v1, cs, "UP", dio))
        dio_ports.append(0x100 + i)

    lines.append(connect_1x2("STARS", 0x280, 12, 31, "UP", 13, 31, "UP", ha))
    write(cfg / "manyring.csv", "\n".join(lines))
    write(cfg / "Network_parameter_common.csv",
          "reservedChangeRingSlot false\nreservedChangeRingSlotNum 2\n"
          f"etagReserveCycle {etag_reserve_cycle}\nflowCtrl_En false\n")
    for ring in range(28):
        n = H_CS[ring] if ring < 12 else V_CS[ring]
        hot = {(n - 1, 0), (n // 2, n // 2 + 1)}
        write_ring_csv(cfg / f"Network_parameter{ring}.csv", n, links=link_overrides(n, 4, hot))
        write(cfg / f"Network_parameter{ring}.csv_Req", "\n".join(flow_req_overlay(flow_req, n, fc)))
        dat = flow_req_overlay(flow_dat, n, fc)
        if reserved_slots != "off":
            dat.extend(["reservedChangeRingSlot true",
                        f"reservedChangeRingSlotNum {reserved_slot_num}"])
            if reserved_slots in ("rbrg", "both"):
                cp_max = 15 if ring < 12 else 11
                dat.append("Change_Ring_Slot " + " ".join(str(i) for i in range(cp_max + 1)))
            if reserved_slots in ("dio", "both") and ring >= 12:
                dat.append("Change_Ring_3DIO_Slot 12 13 14 15")
        if flow_dat or reserved_slots != "off":
            write(cfg / f"Network_parameter{ring}.csv_Dat", "\n".join(dat))
    return {
        "die": "bottom",
        "ring_cnt": 28,
        "Hring_cnt": 12,
        "connect_points": len(hv),
        "d2d": list(range(0x00, 0x20)),
        "d2u": list(range(0x20, 0x2a)),
        "ha": ha_ports,
        "3dio": dio_ports,
        "stars": [0x280],
        "flowCtrl_En": flow_req or flow_dat,
        "flowCtrl_En_req": flow_req,
        "flowCtrl_En_dat": flow_dat,
        "etagReserveCycle": etag_reserve_cycle,
        "itagThreshold": itag_threshold,
        "reserved_slots": reserved_slots,
        "reserved_slot_num": reserved_slot_num,
        "top_facing_3dio": list(range(0x100, 0x11e)),
    }


def occupied_slots(manyring_text):
    used = {}
    errors = []
    for line in manyring_text.splitlines():
        parts = line.split()
        if not parts:
            continue
        if parts[0] == "ConnectPoint":
            triples = [(int(parts[1]), int(parts[2]), parts[3]), (int(parts[4]), int(parts[5]), parts[6])]
            owner = "ConnectPoint"
        elif parts[0] == "ConnectDev":
            triples = []
            i = 3
            while i + 2 < len(parts) - 1:
                triples.append((int(parts[i]), int(parts[i + 1]), parts[i + 2]))
                i += 3
            owner = f"{parts[1]} {parts[2]}"
        else:
            continue
        for ring, cs, side in dict.fromkeys(triples):
            key = (ring, cs, side)
            if key in used:
                errors.append(f"{owner} collides with {used[key]} at {key}")
            used[key] = owner
    return errors


def validate(top_meta, bot_meta, out: Path):
    errors = []
    if bot_meta["connect_points"] != 12 * 16:
        errors.append(f"ConnectPoint count {bot_meta['connect_points']} != 192")
    if len(bot_meta["ha"]) != 96:
        errors.append(f"HA count {len(bot_meta['ha'])}")
    if len(bot_meta["3dio"]) != 64:
        errors.append(f"3DIO count {len(bot_meta['3dio'])}")
    if len(top_meta["aic"]) != 20 or len(top_meta["coc"]) != 16:
        errors.append("top AIC/COC counts")
    errors.extend(occupied_slots((out / "parameter_AI_top/ring_cfg/manyring.csv").read_text()))
    errors.extend(occupied_slots((out / "parameter_AI_bottom/ring_cfg/manyring.csv").read_text()))
    if errors:
        raise RuntimeError("; ".join(errors[:8]))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=REPO / "artifacts/soc_sim/config")
    parser.add_argument("--flow-control", choices=("off", "on", "req", "dat", "req_dat"), default="off",
                        help="on is an alias for req; dat enables Dat-channel source FC only")
    parser.add_argument("--top-3dio", choices=("on", "off"), default="on")
    parser.add_argument("--bottom-dat", choices=("auto", "on", "off"), default="auto",
                        help="Dat FC on bottom rings; auto follows --flow-control. "
                             "Write jobs should use off so 3DIO can forward AIC DAT.")
    parser.add_argument("--fc-rate", type=int)
    parser.add_argument("--fc-credit", type=int)
    parser.add_argument("--fc-window", type=int)
    parser.add_argument("--fc-timeout", type=int)
    parser.add_argument("--fc-spread", type=int)
    parser.add_argument("--fc-level", type=str)
    parser.add_argument("--etag-reserve-cycle", type=int, default=10)
    parser.add_argument("--itag-threshold", type=int, default=100)
    parser.add_argument("--itag-policy", choices=("fixed", "age", "deficit"), default="fixed")
    parser.add_argument("--itag-max-tags", type=int, default=1)
    parser.add_argument("--itag-age-boost", type=int, default=4)
    parser.add_argument("--itag-window", type=int, default=64)
    parser.add_argument("--itag-thr-min", type=int, default=1)
    parser.add_argument("--etag-fc", action="store_true")
    parser.add_argument("--etag-max-slots", type=int, default=1)
    parser.add_argument("--etag-fc-level", default="1 2 4 8")
    parser.add_argument("--bottom-reserved-slots",
                        choices=("off", "rbrg", "dio", "both"), default="off")
    parser.add_argument("--bottom-reserved-slot-num", type=int, choices=(1, 2), default=1)
    args = parser.parse_args()
    if args.etag_reserve_cycle < 0:
        parser.error("--etag-reserve-cycle must be >= 0")
    if args.itag_threshold < 1:
        parser.error("--itag-threshold must be >= 1")
    out = args.output.resolve()
    out.mkdir(parents=True, exist_ok=True)
    flow = "req" if args.flow_control == "on" else args.flow_control
    flow_req = flow in ("req", "req_dat")
    flow_dat = flow in ("dat", "req_dat")
    if args.bottom_dat == "on":
        flow_dat_bottom = True
    elif args.bottom_dat == "off":
        flow_dat_bottom = False
    else:
        flow_dat_bottom = flow_dat
    top_3dio = args.top_3dio == "on"
    fc = merge_fc({
        "rate": args.fc_rate,
        "credit": args.fc_credit,
        "window": args.fc_window,
        "timeout": args.fc_timeout,
        "spread": args.fc_spread,
        "level": args.fc_level,
    })
    top = generate_top(out, flow_req, flow_dat, top_3dio, fc,
                       args.etag_reserve_cycle, args.itag_threshold)
    bot = generate_bottom(out, flow_req, flow_dat_bottom, fc,
                          args.etag_reserve_cycle, args.itag_threshold,
                          args.bottom_reserved_slots, args.bottom_reserved_slot_num)
    stamp_itag(out, args.itag_policy, args.itag_max_tags, args.itag_age_boost,
               args.itag_window, args.itag_thr_min)
    stamp_etag(out, args.etag_fc, args.etag_max_slots, args.etag_fc_level)
    if top_3dio:
        validate(top, bot, out)
    else:
        errors = occupied_slots((out / "parameter_AI_top/ring_cfg/manyring.csv").read_text())
        errors.extend(occupied_slots((out / "parameter_AI_bottom/ring_cfg/manyring.csv").read_text()))
        if len(top["aic"]) != 20 or len(top["coc"]) != 16:
            errors.append("top AIC/COC counts")
        if errors:
            raise RuntimeError("; ".join(errors[:8]))
    record = {
        "source_documents": ["noc_setup.md", "flowcontrol_setup.md"],
        "assumptions": ASSUMPTIONS,
        "flow_control": flow,
        "top_3dio": args.top_3dio,
        "flowCtrl": fc,
        "etagReserveCycle": args.etag_reserve_cycle,
        "itagThreshold": args.itag_threshold,
        "bottom_reserved_slots": args.bottom_reserved_slots,
        "bottom_reserved_slot_num": args.bottom_reserved_slot_num,
        "flow_control_scope": {
            "top_req_rings": [0, 1] if flow_req else [],
            "top_dat_rings": [0, 1] if flow_dat else [],
            "bottom_req_rings": list(range(28)) if flow_req else [],
            "bottom_dat_rings": list(range(28)) if flow_dat_bottom else [],
            "static_cs": "all_cs",
            "hardware_static_cs": "0x55555 even CS only",
        },
        "top": top,
        "bottom": bot,
        "clocks": {
            "top_noc_ghz": 2.5,
            "bottom_noc_ghz": 1.8,
            "aic_ghz": 1.5,
            "hha_ghz": 2.2,
        },
        "sub_channel_cnt": {"req": 1, "rsp": 2, "snp": 1, "dat": 2},
    }
    write(out / "assumptions.json", json.dumps(record, indent=2))
    print("Config ready: " + str(out), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
