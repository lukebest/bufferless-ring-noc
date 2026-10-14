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
    "The real top manyring (docs/top_ring_cfg/ring_cfg) has no 3DIO ConnectDev, and noc_setup.md 7.2 agrees. connectDevice asserts if the port is missing, so 0x50-0x57 are hung 1x2 DOWN on AIC CS 0,2,4,6,8,11,13,15 with the synthetic port_3dio.toml. Those CS already have an AIC UP port; a DOWN-only CS null-dereferences in TCsHighWay::tryLocalToWay.",
    "The real top manyring attaches 20 AIC ports (0x0-0x13) and 16 COC ports (0x40-0x4f). topology.md and hardware_setup.md say 24 AI cores per die but give no port table. The ConnectDev table is used.",
    "Top AIC/COC ports are share-only (singleSplitEn and doubleSplitEn false), as in the real docs/top_ring_cfg/ring_cfg/port_{aic,coc}.toml and the real bottom HA/3DIO files. SLLC ports use the same setting.",
    "SLLC maxSplitNum is 2 because the documented l1SwapDirection is 2 and TPortConfig asserts that pair.",
    "Bottom-to-bottom D2D is not wired; daw.cfg sllc_link_connect is not modeled.",
    "HBM access latency is 0 because no document gives it. HA clock is 1.8 GHz (bottom TopologyAndIDMap), not the 2.2 GHz in hardware_setup.md 2.11.",
    "mux resource_pool_size and interleave_size are parsed and unused.",
]


ASSUMPTION_LATENCY_INFERRED = (
"Inference, link latency: bottom Network_parameter files were not provided. Ring 0 copies topology.md 5.1 (3/6, 4/7, 3/6, wrap 3/50). Other H links use latency 3 and weight 6, with weight 50 on CS12-13 and on CS24-0 of 25-CS rings. V links use latency 4 and weight 8. One H link is bumped by 1 when the LEFT-port sum would be odd, because TRingConfig asserts an even ring latency."
)

ASSUMPTION_LATENCY_REAL = (
    "Bottom ring link latency, weighted latency, CS_NUM, Node_list and Topology FullRing are the real per-ring tables "
    "docs/Network_parameter0..27.csv (Dat, Rsp) with the real docs/Network_parameterN.csv_Req and _Snp overlays "
    "(commit 11284fe, 2026-10-12), copied verbatim. Their Special_Routing and Change_Ring_*_Slot lines are commented out in "
    "the source and stay commented; reservedChangeRingSlot stays false. Only experiment overlays (e-tag flow control) are "
    "appended after the real lines, and gen_config.py checks generated == docs when none is active."
)

ASSUMPTION_TOP_LATENCY = (
    "Inference, top link latency (--top-source inferred): top links use latency 2; weight 0 on CS9-10, CS10-11, "
    "CS20-0 and 1 elsewhere. Flat 2 is an inference, not a documented value; the real table is in docs/top_ring_cfg."
)

ASSUMPTION_TOP_REAL = (
    "Top ring_cfg is the real parameter_AI_top/ring_cfg copy in docs/top_ring_cfg/ring_cfg (manyring.csv, "
    "Network_parameter_common.csv, Network_parameter{0,1}.csv + _Req/_Dat, port_aic.toml, port_coc.toml), copied "
    "verbatim: link latency 1-3 (42 per ring), weight 0 on CS9-10, CS10-11, CS20-0. Only experiment overlays change it: "
    "flowCtrl lines of _Req are swapped in place, Dat flow control / e-tag lines are appended to _Dat, i-tag keys are "
    "added to the port TOMLs, and the synthetic 3DIO lines are appended to manyring.csv. gen_config.py checks "
    "generated == docs apart from those."
)

ASSUMPTION_FLIT = (
    "DAT flit size: top die 64 B (noc_setup.md:166 ai_flit_min_size 64), bottom die {bottom} B (noc_setup.md:307). "
    "The 3DIO Mux re-flitizes ({ratio} top flit(s) per bottom flit) and keeps a 32 B/cycle, 2.5 GHz link (80 B/ns per direction)."
)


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


def write_port_tomls(cfg: Path, itag=None):
    itag = itag or {}
    # Share buffer is forwarded only when doubleSplitEn is set and singleSplitEn is off.
    write(cfg / "port_aic.toml", toml_base(
        insertAfterRemoval=True, itagThreshold=64, shareBufferEn=True,
        singleSplitEn=False, doubleSplitEn=False,
        inLatency=0, outLatency=1, ejectCbusyEn=False, l1SwapEn=False, l2SwapEn=False,
        **itag,
    ) + channel_section("req", shareBufferDepth=13, maxSplitNum=2, outputBufferDepth=9) +
        channel_section("rsp", shareBufferDepth=9, maxSplitNum=2, outputBufferDepth=9) +
        channel_section("snp", shareBufferDepth=13, maxSplitNum=2, outputBufferDepth=9) +
        channel_section("dat", shareBufferDepth=11, maxSplitNum=1, outputBufferDepth=14))

    write(cfg / "port_coc.toml", toml_base(
        insertAfterRemoval=True, shareBufferEn=True, broadcastSplitEn=True,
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
        insertAfterRemoval=True, shareBufferEn=True, shareBufferDepth=14,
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


TOP_REAL = DOCS / "top_ring_cfg" / "ring_cfg"
REAL_TOP_RING_FILES = ["Network_parameter_common.csv"] + [
    f"Network_parameter{ring}.csv{suffix}" for ring in (0, 1) for suffix in ("", "_Req", "_Dat")]
REAL_TOP_TOMLS = ("port_aic.toml", "port_coc.toml")
REAL_TOP_TOML_PREFIX = "./parameter_AI_top/ring_cfg/"


def real_top_file(name: str) -> str:
    path = TOP_REAL / name
    if not path.exists():
        raise RuntimeError(f"missing real top-die file {path}")
    return path.read_text()


def top_dio_lines(dio_toml: str):
    # Inference: DOWN on AIC CS so the CS is not DOWN-only. See ASSUMPTIONS.
    dio_cs = [0, 2, 4, 6, 8, 11, 13, 15]
    lines = [connect_1x2("3DIO", 0x50 + i, 0, cs, "DOWN", 1, cs, "DOWN", dio_toml) for i, cs in enumerate(dio_cs)]
    return lines, [0x50 + i for i in range(len(dio_cs))]


def replace_keyed_lines(text: str, lines) -> str:
    """Swap each line of text whose first token matches one of lines; append the unmatched ones."""
    new = {line.split()[0]: line for line in lines}
    out, seen = [], set()
    for line in text.splitlines():
        parts = line.split()
        if parts and parts[0] in new:
            seen.add(parts[0])
            out.append(line if parts == new[parts[0]].split() else new[parts[0]])
        else:
            out.append(line)
    out += [line for line in lines if line.split()[0] not in seen]
    return "\n".join(out) + "\n"


def check_top_against_docs(cfg: Path, req_overlay, dat_extra, itag, dio_lines):
    """Raise unless the generated top ring_cfg equals docs/top_ring_cfg/ring_cfg.

    Whitespace is ignored. _Req may differ only on the flowCtrl keys of the overlay, _Dat only by
    the appended experiment lines, manyring.csv only by the toml paths and the appended 3DIO lines.
    The hardware FC table must equal the real _Req flowCtrl lines.
    """
    problems = []
    real_fc = [l for l in _norm_lines(real_top_file("Network_parameter0.csv_Req")) if l.startswith("flowCtrl")]
    if sorted(real_fc) != sorted(_norm_lines("\n".join(flow_req_overlay(False, FC)))):
        problems.append("gen_config FC table differs from the real top _Req flowCtrl lines")
    overlay_keys = {line.split()[0] for line in req_overlay}
    for name in REAL_TOP_RING_FILES:
        got = _norm_lines((cfg / name).read_text())
        want = _norm_lines(real_top_file(name))
        if name.endswith("_Req"):
            if not set(_norm_lines("\n".join(req_overlay))) <= set(got):
                problems.append(f"{name}: flowCtrl overlay missing")
            got = [l for l in got if l.split()[0] not in overlay_keys]
            want = [l for l in want if l.split()[0] not in overlay_keys]
        elif name.endswith("_Dat"):
            want = want + _norm_lines("\n".join(dat_extra))
        if got != want:
            problems.append(f"{name}: differs from docs/top_ring_cfg")
        links = [l for l in got if l.startswith("Link")]
        ring_sum = sum(int(l.split()[-2]) for l in links)
        if links and (ring_sum % 2 or ring_sum >= 200):
            problems.append(f"{name}: ring latency sum {ring_sum} is odd or >= 200")
    if not itag:
        for name in REAL_TOP_TOMLS:
            if _norm_lines((cfg / name).read_text()) != _norm_lines(real_top_file(name)):
                problems.append(f"{name}: differs from docs/top_ring_cfg")
    want = _norm_lines(real_top_file("manyring.csv").replace(REAL_TOP_TOML_PREFIX, str(cfg) + "/"))
    if _norm_lines((cfg / "manyring.csv").read_text()) != want + _norm_lines("\n".join(dio_lines)):
        problems.append("manyring.csv: differs from docs/top_ring_cfg beyond toml paths and 3DIO lines")
    if problems:
        raise RuntimeError("generated top config differs from docs/top_ring_cfg:\n  " + "\n  ".join(problems))
    return True


def generate_top(out: Path, flow_req: bool, fc_table=None, dat_fc=False, itag=None, etag=None, source="real"):
    if source == "inferred":
        return generate_top_inferred(out, flow_req, fc_table, dat_fc, itag, etag)
    if source != "real":
        raise RuntimeError("top source must be real or inferred")
    cfg = out / "parameter_AI_top" / "ring_cfg"
    fc_table = fc_table or FC
    write_port_tomls(cfg, itag)
    for name in REAL_TOP_TOMLS:
        write(cfg / name, with_itag(real_top_file(name), itag))

    real_manyring = real_top_file("manyring.csv")
    devices = {"AIC": [], "COC": []}
    for line in real_manyring.splitlines():
        parts = line.split()
        if parts[:1] == ["ConnectDev"]:
            if parts[1] not in devices:
                raise RuntimeError(f"unexpected top device {parts[1]} in {TOP_REAL / 'manyring.csv'}")
            devices[parts[1]].append(int(parts[2], 16))
    dio_lines, dio_ports = top_dio_lines(str(cfg / "port_3dio.toml"))
    write(cfg / "manyring.csv", real_manyring.replace(REAL_TOP_TOML_PREFIX, str(cfg) + "/").rstrip("\n")
          + "\n\n" + "\n".join(dio_lines))

    req_overlay = flow_req_overlay(flow_req, fc_table)
    dat_extra = (flow_req_overlay(True, fc_table) if dat_fc else []) + (etag_lines(etag) if etag else [])
    write(cfg / "Network_parameter_common.csv", real_top_file("Network_parameter_common.csv"))
    for ring in (0, 1):
        write(cfg / f"Network_parameter{ring}.csv", real_top_file(f"Network_parameter{ring}.csv"))
        write(cfg / f"Network_parameter{ring}.csv_Req",
              replace_keyed_lines(real_top_file(f"Network_parameter{ring}.csv_Req"), req_overlay))
        dat = real_top_file(f"Network_parameter{ring}.csv_Dat").rstrip("\n")
        write(cfg / f"Network_parameter{ring}.csv_Dat", "\n".join([dat] + dat_extra))
    check_top_against_docs(cfg, req_overlay, dat_extra, itag, dio_lines)
    return {"aic": sorted(devices["AIC"]), "coc": sorted(devices["COC"]), "3dio": dio_ports,
            "flowCtrl_En_req": flow_req, "source": "docs/top_ring_cfg/ring_cfg"}


def generate_top_inferred(out: Path, flow_req: bool, fc_table=None, dat_fc=False, itag=None, etag=None):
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
    dio_lines, dio_ports = top_dio_lines(dio)
    lines += dio_lines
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
            if etag.get("uarch"):
                dat_lines.append("etagUarch true")
        write(cfg / f"Network_parameter{ring}.csv_Dat", "\n".join(dat_lines))
    return {"aic": sorted(aic_map), "coc": sorted(coc_map), "3dio": dio_ports,
            "flowCtrl_En_req": flow_req, "source": "inferred (legacy gen_config.py tables)"}


REAL_BOTTOM_TOMLS = ("port_ha.toml", "port_ha_special_routing.toml", "port_3dio.toml",
                     "port_ChangeRing_cc.toml", "port_ChangeRing_cw.toml")


def with_itag(text: str, itag=None) -> str:
    if not itag:
        return text
    def cell(v):
        if isinstance(v, bool):
            return "true" if v else "false"
        return str(v)
    extra = "".join(f"{k} = {cell(v)}\n" for k, v in itag.items())
    return text.replace("[common]\n", "[common]\n" + extra, 1)


def copy_real_bottom_tomls(cfg: Path, itag=None):
    for name in REAL_BOTTOM_TOMLS:
        text = (DOCS / name).read_text()
        if name != "port_ChangeRing_cc.toml" and name != "port_ChangeRing_cw.toml":
            text = with_itag(text, itag)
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


def etag_lines(etag):
    lines = [
        "etagFcEn true",
        f"etagMaxReserveSlots {etag['slots']}",
        "etagFcLevel " + " ".join(str(v) for v in etag["levels"]),
    ]
    if etag.get("uarch"):
        lines.append("etagUarch true")
    return lines


def real_bottom_table(ring: int, suffix: str = "") -> str:
    path = DOCS / f"Network_parameter{ring}.csv{suffix}"
    if not path.exists():
        raise RuntimeError(f"missing real bottom ring table {path}")
    return path.read_text()


def _norm_lines(text: str):
    return [" ".join(line.split()) for line in text.splitlines() if line.strip()]


def check_bottom_against_docs(cfg: Path, etag=None, rings=range(28)):
    """Raise unless every generated bottom ring file equals docs/Network_parameterN.csv(_Req/_Snp).

    Whitespace is ignored. With an active experiment overlay (e-tag flow control) the base
    table may differ only by the appended overlay lines. Also checks the TRingConfig
    asserts that depend only on the tables: even ring latency, < 200 per table.
    """
    expect_extra = _norm_lines("\n".join(etag_lines(etag))) if etag else []
    problems = []
    for ring in rings:
        for suffix in ("", "_Req", "_Snp"):
            name = f"Network_parameter{ring}.csv{suffix}"
            gen = cfg / name
            if not gen.exists():
                problems.append(f"{name}: not generated")
                continue
            got = _norm_lines(gen.read_text())
            want = _norm_lines(real_bottom_table(ring, suffix))
            if suffix == "" and expect_extra:
                if got[:len(want)] != want or got[len(want):] != expect_extra:
                    problems.append(f"{name}: differs from docs beyond the e-tag overlay lines")
            elif got != want:
                problems.append(f"{name}: differs from docs")
            # "Link (CS a 1) (CS b 0) <latency> <weighted latency>"
            ring_sum = sum(int(l.split()[-2]) for l in got if l.startswith("Link"))
            if ring_sum % 2 or ring_sum >= 200:
                problems.append(f"{name}: ring latency sum {ring_sum} is odd or >= 200")
    if problems:
        raise RuntimeError("generated bottom config differs from docs:\n  " + "\n  ".join(problems))
    return True


def generate_bottom(out: Path, itag=None, etag=None, latency_source="real"):
    cfg = out / "parameter_AI_bottom" / "ring_cfg"
    write_port_tomls(cfg, itag)
    copy_real_bottom_tomls(cfg, itag)
    stats = write_real_bottom_manyring(cfg)
    # noc_setup.md 4.2 common. No etagReserveCycle on the bottom die.
    write(cfg / "Network_parameter_common.csv",
          "reservedChangeRingSlot false\nreservedChangeRingSlotNum 2\nflowCtrl_En false\n")
    if latency_source not in ("real", "inferred"):
        raise RuntimeError("bottom latency source must be real or inferred")

    if latency_source == "real":
        for ring in range(28):
            base = real_bottom_table(ring)
            if etag:
                base = base.rstrip("\n") + "\n" + "\n".join(etag_lines(etag)) + "\n"
            # Written byte-for-byte (write() would only add a missing final newline).
            write(cfg / f"Network_parameter{ring}.csv", base)
            write(cfg / f"Network_parameter{ring}.csv_Req", real_bottom_table(ring, "_Req"))
            write(cfg / f"Network_parameter{ring}.csv_Snp", real_bottom_table(ring, "_Snp"))
        check_bottom_against_docs(cfg, etag)
        stats["latency_source"] = "docs/Network_parameter0..27.csv + _Req/_Snp (commit 11284fe)"
        return stats

    for ring in range(28):
        for suffix in ("_Req", "_Snp"):
            stale = cfg / f"Network_parameter{ring}.csv{suffix}"
            if stale.exists():
                stale.unlink()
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
            ring_lines += etag_lines(etag)
        write(cfg / f"Network_parameter{ring}.csv", "\n".join(ring_lines))

    stats["latency_source"] = "inferred (legacy gen_config.py tables)"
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
    parser.add_argument("--bottom-latency-source", choices=("real", "inferred"), default="real",
                        help="real: docs/Network_parameterN.csv(+_Req/_Snp); inferred: legacy flat tables")
    parser.add_argument("--top-source", choices=("real", "inferred"), default="real",
                        help="real: docs/top_ring_cfg/ring_cfg; inferred: legacy tables (flat link latency 2, "
                             "COC inLatency 1), the pre-2026-10-14 top die")
    parser.add_argument("--bottom-flit-bytes", type=int, default=128,
                        help="bottom-die DAT flit bytes recorded in assumptions.json (the simulator flag sets the model)")
    args = parser.parse_args()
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
    top = generate_top(out, flow_req, fc_table, experiment,
                       itag if args.itag_scope in ("all", "top") else {}, top_etag, args.top_source)
    bot = generate_bottom(out, itag if args.itag_scope in ("all", "bottom") else {}, bot_etag,
                          args.bottom_latency_source)
    record = {
        "source_documents": ["topology.md", "noc_setup.md", "flowcontrol_setup.md", "hardware_setup.md"],
        "assumptions": ASSUMPTIONS + (
            [ASSUMPTION_LATENCY_REAL] if args.bottom_latency_source == "real" else [ASSUMPTION_LATENCY_INFERRED]) + (
            [ASSUMPTION_TOP_REAL] if args.top_source == "real" else [ASSUMPTION_TOP_LATENCY]) + [ASSUMPTION_FLIT.format(
                bottom=args.bottom_flit_bytes, ratio=max(1, args.bottom_flit_bytes // 64))],
        "top_source": args.top_source,
        "bottom_latency_source": args.bottom_latency_source,
        "bottom_flit_bytes": args.bottom_flit_bytes,
        "top_flit_bytes": 64,
        "flow_control": args.flow_control,
        "fc_profile": args.fc_profile,
        "itag_policy": args.itag_policy,
        "itag_scope": args.itag_scope,
        "etag_scope": args.etag_scope,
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
            f"DAT flit 64 B (top) vs 128 B (bottom): using top 64, bottom {args.bottom_flit_bytes}",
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
