#!/usr/bin/env python3
"""Generate the bottom-die (DV200) NoC topology figures from the repo config.

Inputs (read only):
  docs/bottom_manyring.csv  rings / RBRG (ConnectPoint) / devices (ConnectDev)
  docs/bottom_daw.cfg       D2D link map, PG list, 3DIO top die (raw config, treated as real)
  docs/Network_parameter<N>.csv[_Req|_Snp]  CS_NUM, Node_list, Topology, Link chain per ring

Provenance: CS_NUM and Topology come from the real Network_parameter files; the three
variants of each ring must agree and the Link chain must close (CS N-1 -> CS0).

Outputs (this directory):
  bottom_die_noc_topology.svg/.png   Figure 1  geometric topology + all mount points
  bottom_die_mount_map.svg/.png      Figure 2  exact attachment tables
  bottom_die_topology_facts.json     machine-readable facts

python3 stdlib only; PNGs are rendered with rsvg-convert.
"""
import argparse
import collections
import html
import json
import math
import re
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
DOCS = REPO / "docs"

FONT = "Noto Sans CJK SC, Noto Sans CJK TC, sans-serif"
H_RINGS = list(range(12))
V_RINGS = list(range(12, 28))
DEV_TYPES = ["HA", "3DIO", "D2D_SLLC", "D2U_SLLC", "STARS"]


LANG = "zh"


def L(zh, en):
    """Pick the text of the active output language (Figure 1 only; Figure 2 / JSON stay Chinese)."""
    return en if LANG == "en" else zh


PANEL1_EN = "3DIO attach-point comparison (docs/dv200-overall-floorplan.svg layout)"


def set_lang(lang):
    """Language-dependent layout parameters; the zh values are the original ones."""
    global LANG, HEADER_H, COL_W
    LANG = lang
    HEADER_H = 700 if lang == "zh" else EN_HEADER_H
    COL_W = 1960.0 if lang == "zh" else EN_COL_W


def fail(msg):
    raise AssertionError(msg)


def check(cond, msg):
    if not cond:
        fail(msg)


LINK_RE = re.compile(r"Link\s*\(\s*CS\s+(\d+)\s+(\d+)\s*\)\s*\(\s*CS\s+(\d+)\s+(\d+)\s*\)\s+\d+\s+\d+")


def parse_network_parameters():
    csn, topo = {}, {}
    for ring in range(28):
        seen = set()
        for suf in ("", "_Req", "_Snp"):
            p = DOCS / f"Network_parameter{ring}.csv{suf}"
            n = t = nodes = None
            chain = []
            for line in p.read_text().splitlines():
                body = line.split("#", 1)[0].strip()
                if body.startswith("CS_NUM"):
                    n = int(body.split()[1])
                elif body.startswith("Node_list"):
                    nodes = [int(x) for x in body.split()[1:]]
                elif body.startswith("Topology"):
                    t = body.split()[1]
                elif body.startswith("Link"):
                    m = LINK_RE.fullmatch(body)
                    check(m, f"{p.name}: bad Link line {body!r}")
                    chain.append(tuple(int(x) for x in m.groups()))
            check(t in ("FullRing", "HalfRing"), f"{p.name}: Topology {t}")
            check(nodes == list(range(n)), f"{p.name}: Node_list is not 0..{n - 1}")
            hops = n if t == "FullRing" else n - 1
            check(chain == [(i, 1, (i + 1) % n, 0) for i in range(hops)], f"{p.name}: Link chain does not match {t}")
            seen.add((n, t))
        check(len(seen) == 1, f"ring {ring}: base/_Req/_Snp disagree {seen}")
        csn[ring], topo[ring] = seen.pop()
    return csn, topo


CSN, TOPO = parse_network_parameters()


# ----------------------------------------------------------------------------
# 1. parsing
# ----------------------------------------------------------------------------
def toks(line):
    return line.split("#", 1)[0].split()


def parse_manyring():
    ring_cnt = hring_cnt = None
    rbrg, devices = [], []
    for ln, line in enumerate((DOCS / "bottom_manyring.csv").read_text().splitlines(), 1):
        t = toks(line)
        if not t:
            continue
        if t[0] == "ring_cnt":
            ring_cnt = int(t[1])
        elif t[0] == "Hring_cnt":
            hring_cnt = int(t[1])
        elif t[0] == "ConnectPoint":
            check(len(t) == 9, f"line {ln}: ConnectPoint field count {len(t)}")
            sr, sc, sp, dr, dc, dp = int(t[1]), int(t[2]), t[3], int(t[4]), int(t[5]), t[6]
            check(sp == "UP" and dp == "UP", f"line {ln}: non-UP RBRG port")
            kinds = set()
            for cfg in (t[7], t[8]):
                m = re.search(r"port_ChangeRing_(cc|cw)\.toml$", cfg)
                check(m, f"line {ln}: unknown RBRG cfg {cfg}")
                kinds.add(m.group(1))
            check(len(kinds) == 1, f"line {ln}: src/dst cfg differ")
            rbrg.append(dict(h_ring=sr, h_cs=sc, v_ring=dr, v_cs=dc, cfg=kinds.pop(), line=ln))
        elif t[0] == "ConnectDev":
            typ, port, body, toml = t[1], t[2].lower(), t[3:-1], t[-1]
            check(len(body) in (12, 24), f"line {ln}: ConnectDev body length {len(body)}")
            attach = []
            for a in range(len(body) // 12):
                trip = [(int(body[12 * a + 3 * i]), int(body[12 * a + 3 * i + 1]), body[12 * a + 3 * i + 2])
                        for i in range(4)]
                check(len(set(trip)) == 1, f"line {ln}: per-channel triples differ {trip}")
                r, c, s = trip[0]
                check(s in ("UP", "DOWN"), f"line {ln}: side {s}")
                attach.append(dict(ring=r, cs=c, side=s))
            devices.append(dict(type=typ, port=port, attach=attach, toml=Path(toml).name, line=ln))
    check(ring_cnt == 28 and hring_cnt == 12, "ring_cnt/Hring_cnt")
    return rbrg, devices


def parse_daw():
    pg, links, io_links, tdio = {}, {}, {}, {}
    for line in (DOCS / "bottom_daw.cfg").read_text().splitlines():
        t = toks(line)
        if not t:
            continue
        if t[0] == "sllc_d2d_pg_list":
            pg[int(t[1])] = [int(x) for x in t[2:]]
        elif t[0] == "sllc_link_connect":
            sd, si, td, ti = (int(x) for x in t[1:5])
            if sd == 0:
                if td == 7:
                    check(si not in links, f"duplicate sllc_link_connect {si}")
                    links[si] = ti
                else:
                    io_links[si] = (td, ti)
        elif t[0] == "3Dio_link_connect":
            sd, idx, td, tio = (int(x) for x in t[1:5])
            if sd == 0:
                tdio[idx] = (td, tio)
    return pg, links, io_links, tdio


# ----------------------------------------------------------------------------
# 2. structural facts
# ----------------------------------------------------------------------------
class DSU:
    def __init__(self, items):
        self.p = {i: i for i in items}

    def find(self, x):
        while self.p[x] != x:
            self.p[x] = self.p[self.p[x]]
            x = self.p[x]
        return x

    def union(self, a, b):
        self.p[self.find(a)] = self.find(b)


def lane_of(ring, cs):
    return "A" if cs <= (CSN[ring] - 1) // 2 else "B"


def lane_cs(ring, lane):
    n = CSN[ring]
    la = (n - 1) // 2
    return list(range(0, la + 1)) if lane == "A" else list(range(la + 1, n))


def lane_k(ring, cs):
    la = (CSN[ring] - 1) // 2
    return cs if cs <= la else cs - (la + 1)


def hexs(ring_ids):
    return "{" + ",".join(str(r) for r in ring_ids) + "}"


def analyse(rbrg, devices, pg, links, io_links, tdio):
    facts = {}
    log = []
    # --- rings
    check(sum(CSN[r] for r in range(28)) == 840, "total CS != 840")
    check(set(CSN) == set(range(28)), "CS dict keys")
    check(all(t == "FullRing" for t in TOPO.values()), f"non-FullRing rings: {TOPO}")
    log.append("rings: 28 = 12 HRing (id<12, TMultiRing::isHRing) + 16 VRing; all Topology FullRing "
               "(Network_parameter*.csv: closed Link chain incl. CS N-1 -> CS0; CC+CW at every CS => bidirectional); "
               "HalfRing count = 0")
    by_cs = collections.defaultdict(list)
    for r in range(28):
        by_cs[CSN[r]].append(r)
    log.append("CS counts: " + "; ".join(f"{n}CS: {hexs(v)}" for n, v in sorted(by_cs.items())) + "; total CS = 840")

    # --- RBRG
    check(len(rbrg) == 192, f"RBRG count {len(rbrg)}")
    for b in rbrg:
        check(b["h_ring"] in H_RINGS and b["v_ring"] in V_RINGS, f"RBRG not H->V line {b['line']}")
        check(b["h_cs"] < CSN[b["h_ring"]] and b["v_cs"] < CSN[b["v_ring"]], f"RBRG cs out of range line {b['line']}")
    pair_cfg = collections.defaultdict(list)
    for b in rbrg:
        pair_cfg[(b["h_ring"], b["v_ring"])].append(b["cfg"])
    for k, v in pair_cfg.items():
        check(sorted(v) == ["cc", "cw"], f"H-V pair {k} cfgs {v} != [cc,cw]")
    per_h = collections.Counter(b["h_ring"] for b in rbrg)
    per_v = collections.Counter(b["v_ring"] for b in rbrg)
    hv = collections.defaultdict(set)
    for b in rbrg:
        hv[b["h_ring"]].add(b["v_ring"])
        hv[b["v_ring"]].add(b["h_ring"])
    for h in H_RINGS:
        check(per_h[h] == 16 and len([x for x in hv[h]]) == 8, f"H{h}: {per_h[h]} RBRG / {len(hv[h])} V rings")
    for v in V_RINGS:
        check(per_v[v] == 12 and len(hv[v]) == 6, f"V{v}: {per_v[v]} RBRG / {len(hv[v])} H rings")
    check(len(pair_cfg) == 96, f"distinct H-V pairs {len(pair_cfg)} != 96")
    log.append("RBRG: 192 lines, 96 distinct H-V pairs each exactly {cc,cw}; every HRing 16 RBRG -> 8 distinct VRings; "
               "every VRing 12 RBRG -> 6 distinct HRings; all UP-UP")
    # unique (ring,cs) among RBRG endpoints
    ends = collections.Counter()
    for b in rbrg:
        ends[(b["h_ring"], b["h_cs"])] += 1
        ends[(b["v_ring"], b["v_cs"])] += 1
    check(max(ends.values()) == 1, "two RBRG endpoints on the same (ring,cs)")

    # --- planes
    dsu = DSU(range(28))
    for b in rbrg:
        dsu.union(b["h_ring"], b["v_ring"])
    comps = collections.defaultdict(list)
    for r in range(28):
        comps[dsu.find(r)].append(r)
    check(len(comps) == 2, f"{len(comps)} planes != 2")
    plane_sets = sorted(comps.values(), key=lambda c: c[0])
    check(0 in plane_sets[0], "ring 0 not in first component")
    planes = {"A": plane_sets[0], "B": plane_sets[1]}
    expA = [0, 3, 4, 7, 8, 11, 12, 14, 16, 18, 21, 23, 25, 27]
    expB = [1, 2, 5, 6, 9, 10, 13, 15, 17, 19, 20, 22, 24, 26]
    check(planes["A"] == expA and planes["B"] == expB, f"plane membership differs: {planes}")
    plane_of = {r: p for p, rs in planes.items() for r in rs}
    log.append(f"planes (union-find over 192 ConnectPoints) = 2 components: A={planes['A']} B={planes['B']}")
    facts["planes"] = planes
    facts["plane_of"] = plane_of

    # --- devices
    cnt = collections.Counter(d["type"] for d in devices)
    check(dict(cnt) == {"3DIO": 96, "HA": 96, "STARS": 1, "D2D_SLLC": 32, "D2U_SLLC": 10}, f"device counts {cnt}")
    ports = collections.Counter(d["port"] for d in devices)
    check(max(ports.values()) == 1, "duplicate device port")
    for d in devices:
        p = int(d["port"], 16)
        rng = {"3DIO": (0x100, 0x15f), "HA": (0x200, 0x25f), "STARS": (0x280, 0x280),
               "D2D_SLLC": (0x00, 0x1f), "D2U_SLLC": (0x20, 0x29)}[d["type"]]
        check(rng[0] <= p <= rng[1], f"port {d['port']} outside range for {d['type']}")
        check(len(d["attach"]) == (1 if d["type"] == "D2D_SLLC" else 2), f"{d['port']} attach count")
        for a in d["attach"]:
            check(a["cs"] < CSN[a["ring"]], f"{d['port']} cs out of range")
        if d["type"] == "HA":
            check(d["toml"] in ("port_ha.toml", "port_ha_special_routing.toml"), "HA toml")
    special_ha = [d["port"] for d in devices if d["toml"] == "port_ha_special_routing.toml"]
    check(len(special_ha) == 8, "HA special routing count")

    # (ring,cs,side) collisions and out-of-range
    use = collections.defaultdict(list)
    for b in rbrg:
        use[(b["h_ring"], b["h_cs"], "UP")].append(f"RBRG(V{b['v_ring']} {b['cfg']})")
        use[(b["v_ring"], b["v_cs"], "UP")].append(f"RBRG(H{b['h_ring']} {b['cfg']})")
    for d in devices:
        for a in d["attach"]:
            use[(a["ring"], a["cs"], a["side"])].append(f"{d['type']} {d['port']}")
    collisions = {k: v for k, v in use.items() if len(v) > 1}
    facts["collisions"] = collisions
    multi_cs = collections.defaultdict(list)
    for (r, c, s), v in use.items():
        multi_cs[(r, c)].append((s, v))
    facts["multi_side_cells"] = {k: v for k, v in multi_cs.items() if len(v) > 1}
    log.append(f"(ring,cs,side) collisions: {len(collisions)}" +
               (f" -> {collisions}" if collisions else " (none)") +
               f"; cells hosting both UP and DOWN attachments: {len(facts['multi_side_cells'])}")

    # 1x2 plane straddling
    exceptions, straddle = [], 0
    for d in devices:
        if len(d["attach"]) == 2:
            pa, pb = plane_of[d["attach"][0]["ring"]], plane_of[d["attach"][1]["ring"]]
            if pa != pb:
                straddle += 1
            else:
                exceptions.append((d["type"], d["port"], d["attach"]))
    n12 = sum(1 for d in devices if len(d["attach"]) == 2)
    d2d_planes = collections.Counter(plane_of[d["attach"][0]["ring"]] for d in devices if d["type"] == "D2D_SLLC")
    log.append(f"1x2 devices: {n12}; straddle plane A/B: {straddle}; exceptions: {exceptions if exceptions else 'none'}; "
               f"D2D_SLLC (1x1) plane split: {dict(d2d_planes)}")
    facts["straddle_exceptions"] = exceptions

    # per-type position summaries
    def ring_cs_summary(typ):
        s = collections.defaultdict(set)
        for d in devices:
            if d["type"] == typ:
                for a in d["attach"]:
                    s[a["ring"]].add((a["cs"], a["side"]))
        return s

    ha = ring_cs_summary("HA")
    check(all(r in V_RINGS for r in ha) and len(ha) == 16, "HA must sit on all 16 V rings only")
    log.append("HA: all on VRings; per-ring attach counts " +
               str({r: len(ha[r]) for r in sorted(ha)}) + "; special-routing HA ports " + str(special_ha))
    t3 = ring_cs_summary("3DIO")
    n3h = sum(1 for d in devices if d["type"] == "3DIO" and d["attach"][0]["ring"] in H_RINGS)
    n3v = sum(1 for d in devices if d["type"] == "3DIO" and d["attach"][0]["ring"] in V_RINGS)
    for d in devices:
        if d["type"] == "3DIO":
            p = int(d["port"], 16)
            check(all(a["side"] == "UP" for a in d["attach"]), "3DIO DOWN")
            ra, rb = d["attach"][0]["ring"], d["attach"][1]["ring"]
            check((ra in H_RINGS) == (p % 2 == 0) and (rb in H_RINGS) == (p % 2 == 0),
                  f"3DIO {d['port']}: parity vs H/V mismatch")
            check(ra // 2 == rb // 2 and ra != rb, f"3DIO {d['port']} not on a ring pair")
    check(n3h == 48 and n3v == 48, "3DIO H/V split")
    log.append(f"3DIO: {n3h} on HRing pairs (even port 0x100+2*idx), {n3v} on VRing pairs (odd port 0x101+2*idx); all UP, all 1x2 on a ring pair")
    stars = [d for d in devices if d["type"] == "STARS"][0]
    log.append(f"STARS: {stars['port']} 1x2 at rings {[a['ring'] for a in stars['attach']]} CS {stars['attach'][0]['cs']}")

    # D2D
    d2d = [d for d in devices if d["type"] == "D2D_SLLC"]
    for d in d2d:
        r = d["attach"][0]["ring"]
        check(r in V_RINGS and d["attach"][0]["side"] == "UP", "D2D must be UP on a VRing")
    for r in V_RINGS:
        cs = sorted(d["attach"][0]["cs"] for d in d2d if d["attach"][0]["ring"] == r)
        check(cs == [0, CSN[r] - 1], f"V{r} D2D cs {cs} != [0,N-1]")
    log.append("D2D_SLLC: 32 x 1x1, 2 per VRing at CS0 and CS N-1 of every VRing (asserted); ports follow ring order 0x00,0x01 on V12 ...")
    pg0 = pg[0]
    check(pg0 == [0, 8, 16, 24], f"die0 PG list {pg0}")
    check(set(links) == set(range(32)) - set(pg0), "die0 sllc_link_connect keys != 0..31 minus PG")
    check(set(links.values()) == set(range(32)) - set(pg[7]), "die7 link targets != 0..31 minus die7 PG")
    log.append(f"D2D PG list die0 = {pg0} (no sllc_link_connect line, verified); die7 PG list = {pg[7]} "
               f"(never a link target, verified); {len(links)} die0->die7 links, e.g. 1->{links[1]}, 31->{links[31]}")
    # D2U
    d2u = [d for d in devices if d["type"] == "D2U_SLLC"]
    check(sorted(int(d["port"], 16) for d in d2u) == list(range(0x20, 0x2a)), "D2U ports")
    check(set(io_links) == set(range(32, 42)) and all(v == (14, k) for k, v in io_links.items()), "D2U io-die links")
    down = []
    for d in d2u:
        for a in d["attach"]:
            check(a["ring"] in V_RINGS, "D2U ring")
            check(a["cs"] == (CSN[a["ring"]] - 1) // 2, f"D2U {d['port']} cs {a['cs']} != last laneA CS")
            if a["side"] == "DOWN":
                down.append((d["port"], a["ring"], a["cs"]))
    cs_set = sorted({a["cs"] for d in d2u for a in d["attach"]})
    log.append(f"D2U_SLLC: 10 x 1x2 on VRings at CS {cs_set} == last CS of lane A (turnaround) of each ring (asserted); "
               f"DOWN-side attaches: {down}; all 0x20..0x29 -> IO die 14 (sllc_link_connect 0 32..41 14 32..41)")
    # 3DIO top dies
    for idx in range(48):
        check(idx in tdio and tdio[idx][0] == 1 + idx // 8, f"3DIO idx {idx} top die")
    log.append("3Dio_link_connect (die 0): idx 0..47 -> top die 1+idx//8 verified for all 48 idx; "
               "port 0x100+2i (H pair) and 0x101+2i (V pair) share idx i")
    return facts, log


# ----------------------------------------------------------------------------
# 3. geometry (Figure 1): twin rings drawn as two concentric racetracks
# ----------------------------------------------------------------------------
HEADER_H = 700
EN_HEADER_H = 700                 # --lang en: header height (zh: 700)
I_GAP = 80.0                      # interior gap between the two inner straights of a twin pair
T_GAP = 68.0                      # twin gap: outer straight <-> inner straight
HI = I_GAP / 2                    # inner lane offset from the pair centre line
HG = I_GAP / 2 + T_GAP / 2        # centre of a twin gap (RBRG cell centre line)
RO = I_GAP / 2 + T_GAP            # outer lane offset
PX = 470.0                        # V pair (column) pitch
CS_PITCH = 48.0                   # CS pitch between two anchors (inside a corridor)
END_PITCH = 56.0                  # CS pitch of the extrapolated end runs
EDGE_M = 36.0                     # first non-anchor CS keeps this distance from a pair bundle
EDGE_MH = 64.0                    # same, for the end runs of H lanes (leaves room for V-side CS index labels)
END_EXT = 35.0                    # straights extend this far past the extreme CS before the arc starts
PY = 2 * RO + 2 * EDGE_M + 3 * CS_PITCH   # H pair (row) pitch: bundle + corridor holding <= 4 CS
LAB_W = 190.0                     # room for the H pair ring labels left/right of the racetracks
ROW_GAP = 92.0                    # arcs bottom -> first row level of cross-pair D2U nodes
ROW_LEVEL_GAP = 64.0              # second (staggered) row level

H_PAIRS = [(2 * r, 2 * r + 1) for r in range(6)]
V_PAIRS = [(12 + 2 * j, 13 + 2 * j) for j in range(8)]
PLANE_A_RINGS = [0, 3, 4, 7, 8, 11, 12, 14, 16, 18, 21, 23, 25, 27]


def twin(r):
    return r ^ 1


def row_of(h):          # 0 = top row (H pair 5)
    return 5 - h // 2


def col_of(v):
    return (v - 12) // 2


class Layout:
    def __init__(self, rbrg, devices, plane_of):
        self.plane_of = plane_of
        self.tier = {r: ("outer" if plane_of[r] == "A" else "inner") for r in range(28)}
        # ---- twin structure facts
        for r in range(0, 28, 2):
            check(CSN[r] == CSN[r + 1], f"twin rings {r}/{r + 1} differ in CS_NUM")
            check({plane_of[r], plane_of[r + 1]} == {"A", "B"}, f"twins {r}/{r + 1} not one plane A + one plane B")
        check(sorted(r for r in range(28) if plane_of[r] == "A") == PLANE_A_RINGS, "plane A membership")
        check({CSN[r] for r in H_RINGS} == {24, 25} and {CSN[r] for r in V_RINGS} == {33, 37, 38}, "CS_NUM sets")
        check(H_PAIRS[0] == (0, 1) and V_PAIRS[0] == (12, 13) and V_PAIRS[7] == (26, 27), "pair tables")
        keys = {(b["h_ring"], b["h_cs"], b["v_ring"], b["v_cs"], b["cfg"]) for b in rbrg}
        check(len(keys) == 192, "duplicate RBRG")
        for (h, hc, v, vc, cfg) in keys:
            check((twin(h), hc, twin(v), vc, cfg) in keys, f"RBRG ({h}:{hc},{v}:{vc}) has no twin RBRG")
            check(plane_of[h] == plane_of[v], f"RBRG ({h},{v}) bridges planes")
        cells = collections.defaultdict(list)
        for b in rbrg:
            cells[(b["h_ring"] // 2, col_of(b["v_ring"]), lane_of(b["h_ring"], b["h_cs"]),
                   lane_of(b["v_ring"], b["v_cs"]))].append(b)
        check(len(cells) == 96 and all(len(v) == 2 for v in cells.values()), "crossing cells: not 96 x 2 RBRG")
        for v in cells.values():
            a, b = sorted(v, key=lambda t: t["h_ring"])
            check(twin(a["h_ring"]) == b["h_ring"] and twin(a["v_ring"]) == b["v_ring"] and a["cfg"] == b["cfg"]
                  and a["h_cs"] == b["h_cs"] and a["v_cs"] == b["v_cs"], f"cell {a} / {b} are not twins")
            check(plane_of[a["h_ring"]] != plane_of[b["h_ring"]], "cell holds two RBRG of one plane")
        blocks = collections.Counter((k[0], k[1]) for k in cells)
        check(len(blocks) == 48 and set(blocks.values()) == {2}, "blocks (r,j) are not 48 x 2 occupied cells")
        self.cells = cells
        occ_r = {(b["h_ring"], b["h_cs"]) for b in rbrg} | {(b["v_ring"], b["v_cs"]) for b in rbrg}
        occ_d = {(a["ring"], a["cs"]) for d in devices for a in d["attach"]}
        check(len(occ_r) == 384, "RBRG CS endpoints not unique")
        check(not (occ_r & occ_d), "a CS holds both an RBRG and a device")

        # ---- anchors: ring CS -> (bundle index t, side s)
        anch = {}
        for b in rbrg:
            h, hc, v, vc = b["h_ring"], b["h_cs"], b["v_ring"], b["v_cs"]
            anch[(h, hc)] = (col_of(v), -1 if lane_of(v, vc) == "A" else 1)
            anch[(v, vc)] = (row_of(h), -1 if lane_of(h, hc) == "A" else 1)
        self.anch = anch
        local = {}
        for ring in range(28):
            for lane in "AB":
                local.update({(ring, cs): c for cs, c in self._lane_local(ring, lane).items()})
        for r in range(0, 28, 2):
            for cs in range(CSN[r]):
                check(abs(local[(r, cs)] - local[(r + 1, cs)]) < 1e-9, f"twin CS {r}/{r + 1} cs{cs}: anchors differ")
        check(len(local) == 840, "pos table size")
        hx = [c for (r, cs), c in local.items() if r in H_RINGS]
        vy = [c for (r, cs), c in local.items() if r in V_RINGS]
        self.n_anchor = len(anch)
        # ---- global frame
        x_l_loc, x_r_loc = min(hx) - END_EXT, max(hx) + END_EXT
        y_t_loc, y_b_loc = min(vy) - END_EXT, max(vy) + END_EXT
        self.OX = 30 + LAB_W + 22 + RO - x_l_loc
        self.OY = HEADER_H + 100 + RO - y_t_loc
        self.x_l, self.x_r = self.OX + x_l_loc, self.OX + x_r_loc
        self.y_top, self.y_bot = self.OY + y_t_loc, self.OY + y_b_loc
        self.Xc = [self.OX + j * PX for j in range(8)]
        self.Yc = {r: self.OY + (5 - r) * PY for r in range(6)}          # H pair r -> centre y
        self.pos = {(r, cs): (self.OX if r in H_RINGS else self.OY) + c for (r, cs), c in local.items()}
        self.y_row = self.y_bot + RO + ROW_GAP
        self.W = int(math.ceil(self.x_r + RO + 22 + LAB_W + 30))
        self.H = int(self.y_row + ROW_LEVEL_GAP + 120)
        # ---- racetracks
        self.lanes, self.arcs = [], []
        for ring in range(28):
            for lane in "AB":
                if ring in H_RINGS:
                    self.lanes.append(dict(ring=ring, lane=lane, tier=self.tier[ring], orient="H",
                                           c=self.lane_y(ring, lane), lo=self.x_l, hi=self.x_r))
                else:
                    self.lanes.append(dict(ring=ring, lane=lane, tier=self.tier[ring], orient="V",
                                           c=self.lane_x(ring, lane), lo=self.y_top, hi=self.y_bot))
            R = RO if self.tier[ring] == "outer" else HI
            if ring in H_RINGS:
                cy = self.Yc[ring // 2]
                self.arcs.append(dict(ring=ring, end="wrap", cx=self.x_l, cy=cy, r=R, orient="H"))
                self.arcs.append(dict(ring=ring, end="fold", cx=self.x_r, cy=cy, r=R, orient="H"))
            else:
                cx = self.Xc[col_of(ring)]
                self.arcs.append(dict(ring=ring, end="wrap", cx=cx, cy=self.y_top, r=R, orient="V"))
                self.arcs.append(dict(ring=ring, end="fold", cx=cx, cy=self.y_bot, r=R, orient="V"))
        # every CS lies on its lane straight; strictly monotone in CS order along each lane
        for ring in range(28):
            for lane in "AB":
                cs_list = lane_cs(ring, lane)
                co = [self.pos[(ring, cs)] for cs in cs_list]
                sign = 1 if lane == "A" else -1
                check(all((b - a) * sign >= 40 - 1e-9 for a, b in zip(co, co[1:])), f"ring {ring} lane {lane}: CS pitch < 40 / not monotone")
                lo, hi = (self.x_l, self.x_r) if ring in H_RINGS else (self.y_top, self.y_bot)
                check(all(lo + END_EXT - 1e-9 <= c <= hi - END_EXT + 1e-9 for c in co), f"ring {ring} lane {lane}: CS off the straight")
        # both views of every RBRG give the same cell coordinates
        for b in rbrg:
            h, hc, v, vc = b["h_ring"], b["h_cs"], b["v_ring"], b["v_cs"]
            j, r = col_of(v), h // 2
            xc = self.Xc[j] + (-1 if lane_of(v, vc) == "A" else 1) * HG
            yc = self.Yc[r] + (-1 if lane_of(h, hc) == "A" else 1) * HG
            check(abs(self.pos[(h, hc)] - xc) < 1e-9 and abs(self.pos[(v, vc)] - yc) < 1e-9, f"RBRG anchor mismatch {b}")

    def _lane_local(self, ring, lane):
        isH = ring in H_RINGS
        pitch, nt = (PX, 8) if isH else (PY, 6)
        cs_list = lane_cs(ring, lane)
        order = cs_list if lane == "A" else cs_list[::-1]      # increasing coordinate
        runs, anchors = [[]], []
        for cs in order:
            if (ring, cs) in self.anch:
                t, s = self.anch[(ring, cs)]
                anchors.append((cs, t, s))
                runs.append([])
            else:
                runs[-1].append(cs)
        check([a[1] for a in anchors] == list(range(nt)), f"ring {ring} lane {lane}: anchors {[a[1] for a in anchors]} not 0..{nt - 1} in order")
        out = {}
        for cs, t, s in anchors:
            out[cs] = t * pitch + s * HG
        em = EDGE_MH if isH else EDGE_M
        stagger = -END_PITCH / 2 if (not isH and lane == "B") else 0.0   # keeps CS0 and CS N-1 (both D2D) at different heights
        k = len(runs[0])
        for i, cs in enumerate(runs[0]):
            out[cs] = -RO - em - END_PITCH * (k - 1 - i) + stagger
        k = len(runs[nt])
        for i, cs in enumerate(runs[nt]):
            out[cs] = (nt - 1) * pitch + RO + em + END_PITCH * i
        for m in range(1, nt):
            run = runs[m]
            k = len(run)
            if k:
                check((k - 1) * CS_PITCH / 2 + EDGE_M <= pitch / 2 - RO + 1e-9, f"ring {ring} lane {lane}: {k} CS do not fit between bundles {m - 1}/{m}")
                c = (m - 0.5) * pitch
                for i, cs in enumerate(run):
                    out[cs] = c + (i - (k - 1) / 2) * CS_PITCH
        return out

    # lane coordinates ------------------------------------------------------
    def lane_x(self, ring, lane):
        off = RO if self.tier[ring] == "outer" else HI
        return self.Xc[col_of(ring)] + (-off if lane == "A" else off)

    def lane_y(self, ring, lane):
        off = RO if self.tier[ring] == "outer" else HI
        return self.Yc[ring // 2] + (-off if lane == "A" else off)

    def xy(self, ring, cs):
        lane = lane_of(ring, cs)
        if ring in H_RINGS:
            return (self.pos[(ring, cs)], self.lane_y(ring, lane))
        return (self.lane_x(ring, lane), self.pos[(ring, cs)])

    def arc_points(self, a, n=60):
        pts = []
        for i in range(n + 1):
            phi = math.pi * i / n
            s, c = math.sin(phi), math.cos(phi)
            if a["orient"] == "V":
                pts.append((a["cx"] + a["r"] * c, a["cy"] - a["r"] * s if a["end"] == "wrap" else a["cy"] + a["r"] * s))
            else:
                pts.append((a["cx"] - a["r"] * s if a["end"] == "wrap" else a["cx"] + a["r"] * s, a["cy"] + a["r"] * c))
        return pts


# ----------------------------------------------------------------------------
# svg helpers
# ----------------------------------------------------------------------------
def esc(s):
    return html.escape(str(s), quote=True)


def tw(s, fs):
    return sum(fs * (1.0 if ord(c) > 0x2E80 else 0.6) for c in s)


def f1(x):
    return f"{x:.1f}"


class Svg:
    def __init__(self, W, H):
        self.W, self.H = W, H
        self.layers = collections.defaultdict(list)
        self.root_attrs, self.title = "", ""

    def add(self, layer, s):
        self.layers[layer].append(s)

    def rect(self, layer, x, y, w, h, fill="none", stroke="none", sw=1, extra=""):
        self.add(layer, f'<rect x="{f1(x)}" y="{f1(y)}" width="{f1(w)}" height="{f1(h)}" fill="{fill}" '
                        f'stroke="{stroke}" stroke-width="{sw}" {extra}/>')

    def line(self, layer, x1, y1, x2, y2, stroke="#000", sw=1, extra=""):
        self.add(layer, f'<line x1="{f1(x1)}" y1="{f1(y1)}" x2="{f1(x2)}" y2="{f1(y2)}" stroke="{stroke}" '
                        f'stroke-width="{sw}" {extra}/>')

    def text(self, layer, x, y, s, fs=12, anchor="start", fill="#000", weight="normal", halo=False, extra=""):
        base = (f'x="{f1(x)}" y="{f1(y)}" font-size="{fs}" text-anchor="{anchor}" '
                f'font-weight="{weight}" ')
        if halo:
            self.add(layer, f'<text {base} fill="#fff" stroke="#fff" stroke-width="3.2" stroke-linejoin="round">{esc(s)}</text>')
        self.add(layer, f'<text {base} fill="{fill}" {extra}>{esc(s)}</text>')

    def render(self, order):
        out = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{self.W}" height="{self.H}" '
               f'viewBox="0 0 {self.W} {self.H}" font-family="{FONT}"{self.root_attrs}>']
        if self.title:
            out.append(f"<title>{esc(self.title)}</title>")
        for layer in order:
            out.append(f'<g id="{layer}">')
            out.extend(self.layers.get(layer, []))
            out.append("</g>")
        out.append("</svg>")
        return "\n".join(out)


def overlap(a, b, pad=0.0):
    return not (a[2] + pad <= b[0] or b[2] + pad <= a[0] or a[3] + pad <= b[1] or b[3] + pad <= a[1])


class Placer:
    """Greedy label placer with a spatial grid over all obstacle boxes."""
    CELL = 64

    def __init__(self, W, H):
        self.W, self.H = W, H
        self.boxes = []
        self.grid = collections.defaultdict(list)
        self.crowded = []
        self.displaced = 0
        self.labels = []

    def add_box(self, b):
        i = len(self.boxes)
        self.boxes.append(b)
        c = self.CELL
        for gx in range(int(b[0] // c), int(b[2] // c) + 1):
            for gy in range(int(b[1] // c), int(b[3] // c) + 1):
                self.grid[(gx, gy)].append(i)

    def add_seg(self, p, q, w=1.6):
        dx, dy = q[0] - p[0], q[1] - p[1]
        if abs(dx) < 1e-9 or abs(dy) < 1e-9:
            self.add_box((min(p[0], q[0]) - w, min(p[1], q[1]) - w, max(p[0], q[0]) + w, max(p[1], q[1]) + w))
            return
        n = max(1, int(math.hypot(dx, dy) // 10))
        for k in range(n):
            a = (p[0] + dx * k / n, p[1] + dy * k / n)
            b = (p[0] + dx * (k + 1) / n, p[1] + dy * (k + 1) / n)
            self.add_box((min(a[0], b[0]) - w, min(a[1], b[1]) - w, max(a[0], b[0]) + w, max(a[1], b[1]) + w))

    def _hits(self, b):
        c = self.CELL
        seen = set()
        for gx in range(int(b[0] // c), int(b[2] // c) + 1):
            for gy in range(int(b[1] // c), int(b[3] // c) + 1):
                seen.update(self.grid.get((gx, gy), ()))
        return [self.boxes[i] for i in seen]

    def _free(self, b):
        if b[0] < 2 or b[1] < 2 or b[2] > self.W - 2 or b[3] > self.H - 2:
            return False
        return not any(overlap(b, o, 1.0) for o in self._hits(b))

    @staticmethod
    def dims(lines, fs):
        return max(tw(l, fs) + 0.4 * fs * l.count("→") for l in lines), (fs + 2) * len(lines)   # '→' is full-width in CJK fonts

    def put(self, svg, layer, lines, fs, cands, anchor, align="start", color="#000", tag="", weight="normal", ok=None, attrs="",
            leader_ref=None, strict_only=False):
        """cands: ordered list of (x0, y0, leader) top-left corners of the label box.
        ok(box) -> bool: preferred-position rule; if no free candidate satisfies it, the best free one is used with a leader line."""
        w, h = self.dims(lines, fs)
        lh = fs + 2
        chosen = None
        for strict in ((True, False) if ok else (False,)):
            for i, (x0, y0, ld) in enumerate(cands):
                b = (x0, y0, x0 + w, y0 + h)
                if not self._free(b):
                    continue
                if strict and (not ok(b) or (strict_only and ld)):
                    continue
                chosen = (b, ld or (ok is not None and not strict), i)
                break
            if chosen:
                break
            if strict_only:
                return None
        if chosen is None:
            best = None
            for i, (x0, y0, ld) in enumerate(cands[:12]):
                b = (x0, y0, x0 + w, y0 + h)
                ov = sum(1 for o in self._hits(b) if overlap(b, o, 0))
                if best is None or ov < best[0]:
                    best = (ov, b, ld, i)
            chosen = (best[1], best[2], best[3])
            self.crowded.append((tag, "|".join(lines)))
        b, ld, i = chosen
        self.add_box(b)
        if i != 0:
            self.displaced += 1
        leader = bool(ld and anchor is not None)
        if leader:
            cx = min(max(anchor[0], b[0]), b[2])
            cy = min(max(anchor[1], b[1]), b[3])
            svg.line(layer, anchor[0], anchor[1], cx, cy, "#888", 0.7,
                     extra=f'data-kind="leader" data-ref="{leader_ref}"' if leader_ref else "")
        tx = {"start": b[0], "end": b[2], "middle": (b[0] + b[2]) / 2}[align]
        for k, l in enumerate(lines):
            yb = b[1] + (k + 1) * lh - 3
            extra = f'{attrs} data-x="{f1(tx)}" data-y="{f1(yb)}"' if attrs else ""
            svg.text(layer, tx, yb, l, fs=fs, anchor=align, fill=color, halo=True, weight=weight, extra=extra)
        self.labels.append(dict(layer=layer, tag=tag, box=b, leader=leader, tx=tx, ty=b[1] + lh - 3))
        return b


def side_cands(ay, w, h, side, edge_x, leader_cost=16.0):
    """Label beside a vertical lane: outer edge at edge_x, vertical centre near ay."""
    c = []
    for dx in (0, 70, 140):
        for step in range(0, 10):
            for sg in ((0,) if step == 0 else (1, -1)):
                dy = sg * step * 12
                x0 = edge_x - w - dx if side == "L" else edge_x + dx
                c.append((abs(dy) + dx * 0.5, x0, ay + dy - h / 2))
    c.sort(key=lambda t: t[0])
    return [(x0, y0, cost > leader_cost) for cost, x0, y0 in c]


def vert_cands(ax, w, h, side, edge_y, leader_cost=16.0):
    """Label above ('U', box bottom at edge_y) or below ('D', box top at edge_y) a horizontal lane."""
    c = []
    for dx in (0, 1, -1, 2, -2, 3, -3):
        for dy in (0, 14, 28, 42, 56):
            x0 = ax - w / 2 + dx * (w / 2 + 4)
            y0 = edge_y - h - dy if side == "U" else edge_y + dy
            c.append((abs(dx) * (w / 2 + 4) * 0.6 + dy, x0, y0))
    c.sort(key=lambda t: t[0])
    return [(x0, y0, cost > leader_cost) for cost, x0, y0 in c]


# ----------------------------------------------------------------------------
# Figure 1
# ----------------------------------------------------------------------------
PLANE_COL = {("A", "H"): "#17479e", ("A", "V"): "#4aa3e0", ("B", "H"): "#b3430a", ("B", "V"): "#f0a030"}
DEV_COL = {"HA": "#2e9e4f", "3DIO": "#8e44ad", "D2D_SLLC": "#d6336c", "D2U_SLLC": "#0b7285", "STARS": "#f2b705"}
PG_COL = "#9aa0a6"
TXT_COL = {"HA": "#1f7a39", "3DIO": "#6c3483", "D2D_SLLC": "#b02a5b", "D2U_SLLC": "#0b7285", "STARS": "#7a5c00"}
NODE_R = {"HA": 7.5, "3DIO": 9.0, "D2D_SLLC": 9.0, "D2U_SLLC": 8.5, "STARS": 11.0}
RBRG_W, RBRG_HT = 20.0, 14.0
CS_HALF, CS_HALF_BIG = 3.5, 4.5
LANE_SW = 2.2
D2U_OUT, D2U_IN = 24.0, 20.0
D2U_CLEAR = 10.0
PAR_CLEAR = 12.0
CSL_MAX = 28.0
D2D_OFF = 26.0


def shape_marker(typ, x, y, extra="", col=None):
    col = col or DEV_COL[typ]
    a = f'fill="{col}" stroke="#ffffff" stroke-width="1.2" {extra}'
    r = NODE_R[typ]
    if typ == "HA":
        return f'<circle cx="{f1(x)}" cy="{f1(y)}" r="{r}" {a}/>'
    if typ == "3DIO":
        return f'<polygon points="{f1(x)},{f1(y-r)} {f1(x+r)},{f1(y)} {f1(x)},{f1(y+r)} {f1(x-r)},{f1(y)}" {a}/>'
    if typ == "D2D_SLLC":
        return f'<polygon points="{f1(x)},{f1(y-r)} {f1(x+r)},{f1(y+r*0.8)} {f1(x-r)},{f1(y+r*0.8)}" {a}/>'
    if typ == "D2U_SLLC":
        pts = " ".join(f"{f1(x + r*math.cos(math.radians(60*i)))},{f1(y + r*math.sin(math.radians(60*i)))}" for i in range(6))
        return f'<polygon points="{pts}" {a}/>'
    pts = []
    for i in range(10):
        ang = math.radians(-90 + 36 * i)
        rr = r if i % 2 == 0 else r * 0.45
        pts.append(f"{f1(x + rr*math.cos(ang))},{f1(y + rr*math.sin(ang))}")
    return f'<polygon points="{" ".join(pts)}" {a}/>'


def seg_inter(p1, p2, p3, p4):
    d1 = (p2[0] - p1[0], p2[1] - p1[1])
    d2 = (p4[0] - p3[0], p4[1] - p3[1])
    den = d1[0] * d2[1] - d1[1] * d2[0]
    if abs(den) < 1e-12:
        return None
    w = (p3[0] - p1[0], p3[1] - p1[1])
    t = (w[0] * d2[1] - w[1] * d2[0]) / den
    u = (w[0] * d1[1] - w[1] * d1[0]) / den
    if -1e-9 <= t <= 1 + 1e-9 and -1e-9 <= u <= 1 + 1e-9:
        return (p1[0] + t * d1[0], p1[1] + t * d1[1])
    return None


def seg_rect(p, q, r):
    t0, t1 = 0.0, 1.0
    dx, dy = q[0] - p[0], q[1] - p[1]
    for pp, qq in ((-dx, p[0] - r[0]), (dx, r[2] - p[0]), (-dy, p[1] - r[1]), (dy, r[3] - p[1])):
        if abs(pp) < 1e-12:
            if qq < 0:
                return False
        else:
            t = qq / pp
            if pp < 0:
                if t > t1:
                    return False
                t0 = max(t0, t)
            else:
                if t < t0:
                    return False
                t1 = min(t1, t)
    return True


class Grid:
    def __init__(self, cell=64):
        self.cell, self.items = cell, collections.defaultdict(list)

    def add(self, key, bbox):
        c = self.cell
        for gx in range(int(bbox[0] // c), int(bbox[2] // c) + 1):
            for gy in range(int(bbox[1] // c), int(bbox[3] // c) + 1):
                self.items[(gx, gy)].append((key, bbox))

    def query(self, bbox):
        c, seen = self.cell, {}
        for gx in range(int(bbox[0] // c), int(bbox[2] // c) + 1):
            for gy in range(int(bbox[1] // c), int(bbox[3] // c) + 1):
                for key, bb in self.items.get((gx, gy), ()):
                    seen[key] = bb
        return seen


def ring_pair_lines(typ, pair_rings, tier_of):
    o = [r for r in pair_rings if tier_of[r] == "outer"][0]
    i = [r for r in pair_rings if tier_of[r] == "inner"][0]
    if LANG == "en":
        if typ == "H":
            return [(f"H{o} outer · plane A", o), (f"H{i} inner · plane B", i), (f"{CSN[i]}CS", i)]
        return [(f"V{o} outer · A", o), (f"V{i} inner · B · {CSN[i]}CS", i)]
    if typ == "H":
        return [(f"H{o} 外·平面A", o), (f"H{i} 内·平面B · {CSN[i]}CS", i)]
    return [(f"V{o} 外·A", o), (f"V{i} 内·B · {CSN[i]}CS", i)]


# ----------------------------------------------------------------------------
# 3DIO nodes (idx 0..47) and the right-hand explanatory column of Figure 1
# ----------------------------------------------------------------------------
COL_GAP = 70.0            # main figure -> column
COL_W = 1960.0
EN_COL_W = 1960.0                 # --lang en: right column width (zh: 1960)
P_FS, P_TITLE = 20, 30
P_PANEL_GAP = 70.0
P_H_COL, P_V_COL = "#17479e", "#4aa3e0"      # plane-A H / V colours of the main figure
P_3D_STROKE, P_3D_FILL = "#8e44ad", "#f3e9f8"
P_RED, P_GREY = "#c92a2a", "#adb5bd"


def three_dio_nodes(devices, tdio):
    """One record per 3DIO node idx (2 ports: H port 0x100+2i, V port 0x101+2i) + its dv200-overall-floorplan.svg slot."""
    ports = {}
    for d in devices:
        if d["type"] != "3DIO":
            continue
        idx, sd = divmod(int(d["port"], 16) - 0x100, 2)
        check(0 <= idx < 48, f"3DIO port {d['port']} out of range")
        ports.setdefault(idx, {})[sd] = d
    check(sorted(ports) == list(range(48)) and all(sorted(v) == [0, 1] for v in ports.values()), "3DIO idx / port pairing")
    out, slots = [], {}
    for idx in range(48):
        hd, vd = ports[idx][0], ports[idx][1]
        hr = sorted(a["ring"] for a in hd["attach"])
        vr = sorted(a["ring"] for a in vd["attach"])
        check(all(r in H_RINGS for r in hr) and all(r in V_RINGS for r in vr), f"3DIO#{idx}: H port must sit on H rings, V port on V rings")
        check(hr[0] % 2 == 0 and hr[1] == hr[0] + 1 and vr[0] % 2 == 0 and vr[1] == vr[0] + 1, f"3DIO#{idx}: ports not on twin pairs")
        check(len({a["cs"] for a in hd["attach"]}) == 1 and len({a["cs"] for a in vd["attach"]}) == 1, f"3DIO#{idx}: twin CS numbers differ")
        r, j = hr[0] // 2, col_of(vr[0])
        k = 5 - r                              # floorplan H line (0 = top) <-> H pair 5-k
        band, u = divmod(k, 2)                 # u = 0: upper block of the band (upper H line), 1: lower block
        slot = (band, j, u)
        check(slot not in slots, f"3DIO#{idx} and #{slots.get(slot)} share floorplan slot {slot}")
        slots[slot] = idx
        top, top_io = tdio[idx]
        check(top == 1 + idx // 8 and top_io == idx % 8, f"3DIO#{idx}: top die / io {top},{top_io}")
        check(top == (3 - band if j < 4 else 6 - band), f"3DIO#{idx}: top die T{top} vs floorplan band {band} col {j}")
        out.append(dict(idx=idx, top_die=top, top_io=top_io, h_port=hd["port"], h_rings=hr, h_cs=hd["attach"][0]["cs"],
                        v_port=vd["port"], v_rings=vr, v_cs=vd["attach"][0]["cs"],
                        floorplan_id=f"io-{band}-{j}-{u}", band=band, col=j, u=u))
    check(sorted(slots) == [(b, c, u) for b in range(3) for c in range(8) for u in range(2)], "floorplan slots not all 48 filled")
    return out


def tw_p(s, fs):
    return sum(fs * (1.0 if (ord(c) > 0x2E80 or 0x2190 <= ord(c) <= 0x21FF or 0x25A0 <= ord(c) <= 0x25FF) else 0.6) for c in s)


def wrap_text(s, fs, width):
    toks_ = re.findall(r"[A-Za-z0-9_./\[\]()<>=,;:+*#@%&'\"|\\-]+|\s+|.", s)
    out, cur = [], ""
    for t in toks_:
        if tw_p(cur + t, fs) > width and cur.strip():
            out.append(cur.rstrip())
            cur = "" if t.isspace() else t
        else:
            cur += t
    if cur.strip():
        out.append(cur.rstrip())
    return out


class Side:
    """Drawing helper for the right-hand column; every text / block is registered for the self-checks."""

    def __init__(self, svg, x0, w):
        self.svg, self.x0, self.w, self.x1 = svg, x0, w, x0 + w
        self.items = []

    def reg(self, kind, bb, tag=""):
        check(self.x0 - 0.5 <= bb[0] and bb[2] <= self.x1 + 0.5, f"column {kind} {tag!r} sticks out of the column: {bb} (x range {self.x0}..{self.x1})")
        self.items.append((kind, bb, tag))

    def text(self, x, y, s, fs=P_FS, anchor="start", fill="#222", weight="normal", kind="text", extra=""):
        w = tw_p(s, fs)
        x0 = {"start": x, "end": x - w, "middle": x - w / 2}[anchor]
        self.reg(kind, (x0, y - 0.85 * fs, x0 + w, y + 0.25 * fs), s)
        self.svg.text("panel", x, y, s, fs=fs, anchor=anchor, fill=fill, weight=weight, extra=extra)

    def para(self, x, y, s, fs=P_FS, width=None, fill="#222", step=None, bullet=False, kind="note", weight="normal"):
        step = step or fs * 1.45
        hang = 24 if bullet else 0
        width = (width or (self.x1 - x)) - hang
        for k, ln in enumerate(wrap_text(s, fs, width)):
            if bullet and k == 0:
                self.text(x, y, "•", fs=fs, fill=fill, kind="bullet")
            self.text(x + hang, y, ln, fs=fs, fill=fill, kind=kind, weight=weight)
            y += step
        return y

    def rect(self, x, y, w, h, fill="none", stroke="#444", sw=2, kind="box", tag="", extra=""):
        self.reg(kind, (x, y, x + w, y + h), tag)
        self.svg.rect("panel", x, y, w, h, fill, stroke, sw, extra)

    def line(self, x1, y1, x2, y2, col="#444", sw=3, dash=False):
        self.svg.line("panel", x1, y1, x2, y2, col, sw, 'stroke-dasharray="9 6"' if dash else "")

    def poly(self, pts, col="#444", sw=3, dash=False):
        p = " ".join(f"{f1(x)},{f1(y)}" for x, y in pts)
        self.svg.add("panel", f'<polyline points="{p}" fill="none" stroke="{col}" stroke-width="{sw}" stroke-linejoin="round"'
                              f'{" stroke-dasharray=" + chr(34) + "9 6" + chr(34) if dash else ""}/>')

    def arrow(self, x1, y1, x2, y2, col, sw=4, head=15, dash=False):
        L = math.hypot(x2 - x1, y2 - y1)
        ux, uy = (x2 - x1) / L, (y2 - y1) / L
        bx, by = x2 - ux * head, y2 - uy * head
        self.line(x1, y1, bx, by, col, sw, dash)
        px, py = -uy, ux
        self.svg.add("panel", f'<polygon points="{f1(x2)},{f1(y2)} {f1(bx + px * head * 0.45)},{f1(by + py * head * 0.45)} '
                              f'{f1(bx - px * head * 0.45)},{f1(by - py * head * 0.45)}" fill="{col}"/>')

    def hexagon(self, x, y, r, col):
        pts = " ".join(f"{f1(x + r * math.cos(math.radians(60 * i)))},{f1(y + r * math.sin(math.radians(60 * i)))}" for i in range(6))
        self.reg("node", (x - r, y - r, x + r, y + r))
        self.svg.add("panel", f'<polygon points="{pts}" fill="{col}" stroke="#ffffff" stroke-width="2"/>')

    def bridge(self, cx, cy, cfg, w=110, h=64, fs=30):
        cc = cfg == "cc"
        self.reg("box", (cx - w / 2, cy - h / 2, cx + w / 2, cy + h / 2), f"bridge {cfg}")
        self.svg.add("panel", f'<rect x="{f1(cx - w / 2)}" y="{f1(cy - h / 2)}" width="{f1(w)}" height="{f1(h)}" rx="9" '
                              f'fill="{"#111111" if cc else "#ffffff"}" stroke="#111111" stroke-width="3"/>'
                              f'<text x="{f1(cx)}" y="{f1(cy + fs * 0.35)}" font-size="{fs}" font-weight="bold" text-anchor="middle" '
                              f'fill="{"#ffffff" if cc else "#111111"}">{cfg}</text>')

    def cs_sq(self, cx, cy, s, col, tag=""):
        self.reg("cs", (cx - s / 2, cy - s / 2, cx + s / 2, cy + s / 2), tag)
        self.svg.rect("panel", cx - s / 2, cy - s / 2, s, s, "#ffffff", col, 3)


def side_panel1(S, y0, nodes3):
    svg = S.svg
    S.text(S.x0, y0 + 30, L("3DIO 挂接对照 (按 docs/dv200-overall-floorplan.svg 布局)", "3DIO attach-point comparison (docs/dv200-overall-floorplan.svg layout)"), fs=P_TITLE, weight="bold", kind="title")
    BW, BH, STUB, SPC, CGAP, LM = 170.0, 88.0, 34.0, 215.0, 100.0, 135.0
    OFF = 30.0                                    # V line -> block edge (the V stub)
    xv = [S.x0 + LM + BW + OFF + SPC * j + (CGAP - SPC if j >= 4 else 0.0) for j in range(8)]
    x_hl, x_hr = S.x0 + LM, xv[7] + OFF + BW + 12
    check(x_hr <= S.x1, f"panel 1 too wide: {x_hr} > {S.x1}")
    band_h, band_gap = 2 * STUB + 2 * BH + 20, 110.0
    ytop = y0 + 120
    yl = {2 * b + u: ytop + b * (band_h + band_gap) + (band_h if u else 0.0) for b in range(3) for u in (0, 1)}
    ybot = yl[5]
    # lines (one per twin pair) + labels
    for j in range(8):
        a, b = V_PAIRS[j]
        svg.add("panel", f'<line data-kind="fpline" data-axis="V" data-pair="{j}" data-rings="{a},{b}" x1="{f1(xv[j])}" y1="{f1(ytop - 30)}" '
                         f'x2="{f1(xv[j])}" y2="{f1(ybot + 30)}" stroke="{P_V_COL}" stroke-width="7"/>')
        S.text(xv[j], ytop - 44, f"V{a}/V{b}", fs=P_FS, anchor="middle", fill="#2b7bb0", weight="bold", kind="label")
    for k in range(6):
        r = 5 - k
        svg.add("panel", f'<line data-kind="fpline" data-axis="H" data-pair="{r}" data-rings="{2 * r},{2 * r + 1}" x1="{f1(x_hl)}" y1="{f1(yl[k])}" '
                         f'x2="{f1(x_hr)}" y2="{f1(yl[k])}" stroke="{P_H_COL}" stroke-width="7"/>')
        S.text(x_hl - 14, yl[k] + 7, f"H{2 * r}/H{2 * r + 1}", fs=22, anchor="end", fill=P_H_COL, weight="bold", kind="label")
    # blocks
    for n in sorted(nodes3, key=lambda n: n["idx"]):
        b, c, u = n["band"], n["col"], n["u"]
        left = c < 4
        bx = xv[c] - OFF - BW if left else xv[c] + OFF
        by = yl[2 * b] + STUB if u == 0 else yl[2 * b + 1] - STUB - BH
        hx, hy = bx + BW / 2, yl[2 * b + u]
        vy = by + BH / 2
        svg.add("panel", f'<g data-kind="fp3d" data-idx="{n["idx"]}" data-top="{n["top_die"]}" data-hport="{n["h_port"]}" '
                         f'data-hrings="{n["h_rings"][0]},{n["h_rings"][1]}" data-hcs="{n["h_cs"]}" data-vport="{n["v_port"]}" '
                         f'data-vrings="{n["v_rings"][0]},{n["v_rings"][1]}" data-vcs="{n["v_cs"]}" data-band="{b}" data-col="{c}" '
                         f'data-u="{u}" data-fp-id="{n["floorplan_id"]}">')
        S.line(hx, hy, hx, by if u == 0 else by + BH, P_H_COL, 3)
        S.line(bx + BW if left else bx, vy, xv[c], vy, P_V_COL, 3)
        S.cs_sq(hx, hy, 14, P_H_COL, f"hcs{n['idx']}")
        S.cs_sq(xv[c], vy, 14, P_V_COL, f"vcs{n['idx']}")
        S.rect(bx, by, BW, BH, P_3D_FILL, P_3D_STROKE, 2.5, kind="fp3d", tag=n["idx"], extra='rx="7"')
        S.text(bx + 10, by + 26, f"3D#{n['idx']} →T{n['top_die']}", fs=P_FS, fill="#4a1b66", weight="bold", kind="btxt")
        S.text(bx + 10, by + 52, f"H {n['h_port']} cs{n['h_cs']}", fs=P_FS, fill="#222", kind="btxt")
        S.text(bx + 10, by + 78, f"V {n['v_port']} cs{n['v_cs']}", fs=P_FS, fill="#222", kind="btxt")
        svg.add("panel", "</g>")
    # crossings (one per H pair x V pair)
    for k in range(6):
        for j in range(8):
            S.reg("cross", (xv[j] - 7, yl[k] - 7, xv[j] + 7, yl[k] + 7), f"x{k}{j}")
            svg.rect("panel", xv[j] - 7, yl[k] - 7, 14, 14, "#222222", "#ffffff", 1.5)
    # legend + notes
    def legend_row(x, y, txt, adv):
        lns = wrap_text(txt, P_FS, S.x1 - x)
        for k_, ln in enumerate(lns):
            S.text(x, y + 29 * k_, ln, kind="text")
        return y + adv + 29 * (len(lns) - 1)

    y = ybot + 80
    svg.rect("panel", S.x0 + 4, y - 14, 14, 14, "#222222", "#ffffff", 1.5)
    S.reg("cross", (S.x0 + 4, y - 14, S.x0 + 18, y), "legend-cross")
    y = legend_row(S.x0 + 34, y, L("交叉 = 一个 H对×V对 交叉块, 含 4 个 RBRG (2 cc + 2 cw)",
                                   "crossing = one H-pair × V-pair crossing block, holds 4 RBRG (2 cc + 2 cw)"), 34)
    S.rect(S.x0 + 2, y - 20, 34, 24, P_3D_FILL, P_3D_STROKE, 2.5, kind="box", tag="legend-3d", extra='rx="5"')
    y = legend_row(S.x0 + 50, y, L("3DIO 块 = 一个 3DIO idx: 第 1 行 3D#idx →顶die, 第 2 行 H 口 port 与 CS, 第 3 行 V 口 port 与 CS",
                                   "3DIO block = one 3DIO idx: line 1 3D#idx →top die, line 2 H port: port and CS, line 3 V port: port and CS"), 34)
    S.cs_sq(S.x0 + 10, y - 8, 14, P_H_COL, "legend-csh")
    S.cs_sq(S.x0 + 30, y - 8, 14, P_V_COL, "legend-csv")
    y = legend_row(S.x0 + 50, y, L("小方块 = 该口在对应环上的 CS (floorplan 的 io-cs-h / io-cs-v); 相对位置 左半 col0-3 在 V 线左侧, 右半 col4-7 在右侧",
                                   "small square = the port's CS on the corresponding ring (floorplan io-cs-h / io-cs-v); relative position: "
                                   "left half col0-3 is left of the V line, right half col4-7 is right of it"), 52)
    notes = [
        L("floorplan 每条线 = 一对孪生环 (两条环同号 CS 同时挂载); 6 条横线 = H10/H11 … H0/H1 (上→下), 8 条竖线 = V12/V13 … V26/V27 (左→右), 与主图行列顺序一致.",
          "Each floorplan line = one twin-ring pair (the two twin rings attach at the same CS number); 6 horizontal lines = H10/H11 … H0/H1 (top→bottom), "
          "8 vertical lines = V12/V13 … V26/V27 (left→right), the same row / column order as the main figure."),
        L("每个 3D IO 块 = 一个 3DIO idx = 2 个 port: H 侧 0x100+2i 挂 H(r)/H(r+1) 同号 CS, V 侧 0x101+2i 挂 V(j)/V(j+1) 同号 CS; 顶 die = T(1+i//8), 顶 io = i%8.",
          "Each 3D IO block = one 3DIO idx = 2 ports: the H side 0x100+2i attaches to H(r)/H(r+1) at the same CS number, the V side 0x101+2i attaches to "
          "V(j)/V(j+1) at the same CS number; top die = T(1+i//8), top io = i%8."),
        L("对照结果: 48/48 个块的 H 对 / V 对 / 左右侧 / 上下位置与 bottom_manyring.csv 一致 (映射为推断: floorplan 没有 port 编号; 已在脚本中断言 48 个槽位一一对应).",
          "Result: for 48/48 blocks the H pair / V pair / left-right side / upper-lower position agrees with bottom_manyring.csv (mapping inferred: the floorplan "
          "has no port ids; the script asserts that the 48 slots are matched one-to-one)."),
        L("主图把每个环画成跑道, 两条 lane 分在两侧, 所以同一 idx 的 H 口与 V 口在主图中相距较远, 主图里两者都标 3D#i; 看配对以本图为准.",
          "The main figure draws each ring as a racetrack with its two lanes on opposite sides, so the H port and V port of one idx are far apart there; "
          "both are labelled 3D#i in the main figure — use this panel to see the pairing."),
        L("floorplan 是概念图: 其中 IO / SLLC 方块数量是示意, csv 实际为 32 个 D2D + 10 个 D2U.",
          "The floorplan is a concept view: its IO / SLLC block counts are schematic; the csv has 32 D2D + 10 D2U."),
    ]
    for s in notes:
        y = S.para(S.x0, y, s, bullet=True)
    return y


def d2u_shared_cs(devices):
    """CS that host two attaches (one UP + one DOWN), computed from the csv."""
    use = collections.defaultdict(lambda: collections.defaultdict(list))
    for d in devices:
        for a in d["attach"]:
            use[(a["ring"], a["cs"])][a["side"]].append(f"{d['port']}")
    out = []
    for key in sorted(use):
        sides = use[key]
        if "UP" in sides and "DOWN" in sides:
            check(len(sides["UP"]) == 1 and len(sides["DOWN"]) == 1, f"CS {key}: more than one attach per slot")
            out.append((key, sides["UP"][0], sides["DOWN"][0]))
    return out


def side_panel2(S, y0, rbrg, devices):
    S.text(S.x0, y0 + 30, L("UP 挂载 vs DOWN 挂载", "UP mount vs DOWN mount"), fs=P_TITLE, weight="bold", kind="title")
    # ---- schematic of one CS
    cx, yr = S.x0 + 450, y0 + 140
    S.arrow(S.x0 + 20, yr - 10, S.x0 + 880, yr - 10, P_H_COL, 4)                  # CW stream
    S.arrow(S.x0 + 880, yr + 10, S.x0 + 20, yr + 10, "#e8590c", 4)                # CC stream
    S.rect(cx - 70, yr - 40, 140, 80, "#ffffff", "#111111", 3, kind="box", tag="CS", extra='rx="8"')
    S.arrow(cx - 70, yr - 10, cx + 70, yr - 10, P_H_COL, 4)
    S.arrow(cx + 70, yr + 10, cx - 70, yr + 10, "#e8590c", 4)
    S.text(cx, yr + 34, "CS i", fs=22, anchor="middle", weight="bold", kind="text")
    S.text(S.x0 + 20, yr - 34, L("CC ←: 编号 -1 (到 CS i-1)", "CC ←: index -1 (to CS i-1)"), anchor="start", fill="#e8590c", kind="text")
    S.text(S.x0 + 880, yr - 34, L("CW →: 编号 +1 (到 CS i+1)", "CW →: index +1 (to CS i+1)"), anchor="end", fill=P_H_COL, kind="text")
    tab_y = yr + 40
    for nm, dx, dash in (("UP", -45, False), ("DOWN", 45, True)):
        S.rect(cx + dx - 32, tab_y, 64, 30, "#fff3bf" if not dash else "#e7f5ff", "#111111", 2.5, kind="box", tag=nm)
        S.text(cx + dx, tab_y + 22, nm, fs=20, anchor="middle", weight="bold", kind="text")
        nx = cx + (-160 if dx < 0 else 160)
        ny = tab_y + 30 + 80
        S.poly([(cx + dx, tab_y + 30), (cx + dx, tab_y + 30 + 36), (nx, tab_y + 30 + 36), (nx, ny)], "#333333", 3.5, dash)
        S.rect(nx - 120, ny, 240, 72, "#f8f9fa", "#333333", 2.5, kind="box", tag="NI " + nm, extra='rx="8"')
        S.text(nx, ny + 28, L("NI (设备 / RBRG)", "NI (device / RBRG)"), fs=20, anchor="middle", weight="bold", kind="text")
        S.text(nx, ny + 56, f"m_niList[{nm}_PORT]", fs=20, anchor="middle", kind="text")
    yb = tab_y + 30 + 80 + 72 + 34
    yn = S.para(S.x0 + 20, yb, L("实线 = UP 挂载, 虚线 = DOWN 挂载 (主图同一约定)",
                                 "solid = UP mount, dashed = DOWN mount (same convention as the main figure)"), width=950, step=30, kind="text")
    S.para(S.x0 + 20, yn, L("UP / DOWN 只是同一 CS 的两个本地口槽位, 不表示物理上下或环方向",
                            "UP / DOWN are just the two local-port slots of one CS; they do not mean physical up/down or ring direction"),
           width=950, step=30, kind="text")
    # ---- real examples from the data
    shared = d2u_shared_cs(devices)
    check(len(shared) == 4, f"{len(shared)} CS host two D2U")
    rx = S.x0 + 990
    S.para(rx, y0 + 80, L(f"本 die 实例 (由 csv 计算): {len(shared)} 个 CS 同时挂 UP + DOWN 两个 D2U",
                          f"Real examples in this die (computed from the csv): {len(shared)} CS each host an UP and a DOWN D2U"),
           fs=22, weight="bold", width=S.x1 - rx, step=28, kind="text")
    for i, ((ring, cs), up, dn) in enumerate(shared):
        ox, oy = rx + (i % 2) * 480, y0 + 110 + (i // 2) * 200
        ccx, ccy = ox + 235, oy + 70
        S.rect(ccx - 58, ccy - 30, 116, 60, "#ffffff", "#111111", 3, kind="box", tag=f"ex{i}", extra='rx="7"')
        S.text(ccx, ccy + 7, f"V{ring} cs{cs}", fs=20, anchor="middle", weight="bold", kind="text")
        ux, dx_ = ccx - 160, ccx + 160
        S.hexagon(ux, ccy, 26, DEV_COL["D2U_SLLC"])
        S.hexagon(dx_, ccy, 26, DEV_COL["D2U_SLLC"])
        S.line(ux + 26, ccy, ccx - 58, ccy, "#333333", 3.5)
        S.line(ccx + 58, ccy, dx_ - 26, ccy, "#333333", 3.5, True)
        S.text(ux, ccy - 38, up, fs=20, anchor="middle", fill="#0b7285", weight="bold", kind="text")
        S.text(dx_, ccy - 38, dn, fs=20, anchor="middle", fill="#0b7285", weight="bold", kind="text")
        S.text((ux + 26 + ccx - 58) / 2, ccy + 28, "UP", fs=20, anchor="middle", kind="text")
        S.text((ccx + 58 + dx_ - 26) / 2, ccy + 28, "DOWN", fs=20, anchor="middle", kind="text")
        S.text(ccx, oy + 134, f"V{ring} cs{cs}: {up} UP / {dn} DOWN", fs=20, anchor="middle", kind="text")
    # ---- counts from the data
    up_dev = sum(1 for d in devices for a in d["attach"] if a["side"] == "UP")
    dn_dev = sum(1 for d in devices for a in d["attach"] if a["side"] == "DOWN")
    n_up, n_dn = 2 * len(rbrg) + up_dev, dn_dev
    y = y0 + 540
    bullets = [
        L("每个 CS 有 2 个本地口 UP / DOWN, 各挂 1 个 NI (设备 NI 或 RBRG NI) — include/chi_ring_common.h port_name (LEFT/RIGHT/UP/DOWN, 本地口 = UP/DOWN); TCrossStation m_niList[UP/DOWN].",
          "Each CS has 2 local ports, UP and DOWN, each attaching 1 NI (a device NI or an RBRG NI) — include/chi_ring_common.h port_name "
          "(LEFT/RIGHT/UP/DOWN; local ports = UP/DOWN); TCrossStation m_niList[UP/DOWN]."),
        L("上环 (本地口 → 环): 每个方向对两个本地口轮询 — TCsHighWay::tryLocalToWay (m_localInputTokenList).",
          "Inject (local port → ring): the two local ports are polled round-robin per direction — TCsHighWay::tryLocalToWay (m_localInputTokenList)."),
        L("下环 (环 → 本地口): flit 的 tgtPort 位图在本 CS 置 1 → 送 DOWN 口, 否则送 UP 口 — TCsHighWay::isTgtCs.",
          "Eject (ring → local port): if the flit's tgtPort bitmap has this CS's bit set → DOWN port, otherwise UP port — TCsHighWay::isTgtCs."),
        L("两个口各有独立的 NI 流控参数 upNiflowCtrl* / downNiflowCtrl* (TCsConfig).",
          "Each port has its own NI flow-control parameters upNiflowCtrl* / downNiflowCtrl* (TCsConfig)."),
        L("源码中 UP/DOWN 不表示物理上下或环方向, 只是同一 CS 的两个槽位; 图中约定: 实线 stub = UP, 虚线 stub = DOWN.",
          "In the source UP/DOWN carries no physical up/down or ring-direction meaning; they are just the two slots of one CS; "
          "figure convention: solid stub = UP, dashed stub = DOWN."),
        L(f"本 die: {n_up} 个 UP 挂载端 (RBRG 端 {2 * len(rbrg)} + 设备 attach {up_dev}) / {n_dn} 个 DOWN 挂载端; RBRG / HA / 3DIO / STARS / D2D 全部 UP, "
          f"DOWN 只出现在上述 {len(shared)} 个 CS (同一 CS 挂两个 D2U 时第二个用 DOWN).",
          f"This die: {n_up} UP attach ends (RBRG ends {2 * len(rbrg)} + device attaches {up_dev}) / {n_dn} DOWN attach ends; RBRG / HA / 3DIO / STARS / D2D are all UP, "
          f"DOWN appears only on the {len(shared)} CS above (when one CS hosts two D2U, the second one uses DOWN)."),
    ]
    for s in bullets:
        y = S.para(S.x0, y, s, bullet=True)
    return y


def side_panel3(S, y0):
    S.text(S.x0, y0 + 30, "RBRG-cc vs RBRG-cw", fs=P_TITLE, weight="bold", kind="title")
    # ---- structure sketch
    gy = y0 + 115
    for gx, cfg in ((S.x0 + 40, "cc"), (S.x0 + 460, "cw")):
        S.cs_sq(gx + 20, gy, 40, P_H_COL, f"g{cfg}h")
        S.line(gx + 40, gy, gx + 90, gy, "#555555", 3.5)
        S.bridge(gx + 145, gy, cfg)
        S.line(gx + 200, gy, gx + 250, gy, "#555555", 3.5)
        S.cs_sq(gx + 270, gy, 40, P_V_COL, f"g{cfg}v")
        S.text(gx + 20, gy + 58, L("H 环 CS", "H-ring CS"), anchor="middle", kind="text")
        S.text(gx + 145, gy + 58, "bridge", anchor="middle", kind="text")
        S.text(gx + 270, gy + 58, L("V 环 CS", "V-ring CS"), anchor="middle", kind="text")
    S.para(S.x0 + 860, gy - 20, L("RBRG = 两个 NI (H 环 CS 上一个, V 环 CS 上一个) + 中间的 bridge; 两端 NI 用同一个 toml, 所以下面的规则在两个环上都生效.",
                                  "RBRG = two NIs (one on the H-ring CS, one on the V-ring CS) + the bridge between them; both NIs use the same toml, "
                                  "so the rules below apply on both rings."), width=S.x1 - S.x0 - 860)
    S.text(S.x0, y0 + 215, L("方向定义: CW = CS 编号 +1 (N-1 → 0 回绕), CC = CS 编号 -1 — src/TNetwork.cpp (FullRing 邻居).",
                             "Direction definition: CW = CS index +1 (N-1 → 0 wrap-around), CC = CS index -1 — src/TNetwork.cpp (FullRing neighbours)."), kind="text")
    # ---- two mini diagrams
    oy = y0 + 255
    last_y = 0.0
    for ox, cfg, served in ((S.x0, "cc", "CC"), (S.x0 + 980, "cw", "CW")):
        cx = ox + 450
        lane_cw, lane_cc = oy + 120, oy + 200
        S.text(ox, oy + 30, L(f"{cfg} 桥 (l1SwapDirection = {0 if cfg == 'cc' else 1} → {served} 方向), L1 swap 状态",
                              f"{cfg} bridge (l1SwapDirection = {0 if cfg == 'cc' else 1} → {served} direction) in L1 swap"), fs=24, weight="bold", kind="text")
        S.rect(cx - 70, oy + 85, 140, 150, "#f1f3f5", "#111111", 3, kind="box", tag=f"CS {cfg}", extra='rx="8"')
        S.text(cx, oy + 108, "CS", fs=20, anchor="middle", weight="bold", kind="text")
        for lane_y, name, direction in ((lane_cw, "CW", 1), (lane_cc, "CC", -1)):
            hot = name == served
            col, sw = (P_RED, 6) if hot else (P_GREY, 5)
            a, b = (ox + 30, ox + 870) if direction > 0 else (ox + 870, ox + 30)
            S.arrow(a, lane_y, b, lane_y, col, sw, 16, dash=not hot)
        sym = {"CW": "→", "CC": "←"}
        for name, lane_y, above in (("CW", lane_cw, True), ("CC", lane_cc, False)):
            hot = name == served
            txt = (L(f"{name} 流 {sym[name]}: 与本桥 swap", f"{name} stream {sym[name]}: swaps with this bridge") if hot else
                   L(f"{name} 流 {sym[name]}: Dat 不下环 / 不注入", f"{name} stream {sym[name]}: Dat not ejected / not injected"))
            lns = wrap_text(txt, P_FS, 336)
            for i_, ln in enumerate(lns):
                yy = (lane_y - 20 - (len(lns) - 1 - i_) * 26) if above else (lane_y + 32 + i_ * 26)
                S.text(ox + 30, yy, ln, fill=(P_RED if hot else "#868e96"), weight=("bold" if hot else "normal"), kind="text")
        ni_top = oy + 300
        ys = lane_cc if served == "CC" else lane_cw
        S.arrow(cx - 25, ys, cx - 25, ni_top - 4, P_RED, 4, 14)                  # one flit ejected
        S.arrow(cx + 25, ni_top - 4, cx + 25, ys, P_RED, 4, 14)                  # one flit injected into the same slot
        if LANG == "en":
            ty = oy + 262
            for s_ in ("↓ 1 flit ejected (out)", "↑ 1 flit injected into the same slot (in)"):
                for ln in wrap_text(s_, P_FS, 330):
                    S.text(cx + 135, ty, ln, fill=P_RED, kind="text")
                    ty += 26
        else:
            S.text(cx + 100, oy + 268, "↓ 下环 1 个 (出)", fill=P_RED, kind="text")
            S.text(cx + 100, oy + 294, "↑ 同 slot 上环 1 个 (进)", fill=P_RED, kind="text")
        S.rect(cx - 120, ni_top, 240, 60, "#ffffff", "#111111", 3, kind="box", tag=f"NI {cfg}", extra='rx="8"')
        S.text(cx, ni_top + 38, f"bridge NI ({cfg})", fs=22, anchor="middle", weight="bold", kind="text")
        yy = ni_top + 96
        for txt in (L(f"L1 swap 期间 Dat 只与 {served} 流 swap:", f"During L1 swap, Dat swaps only with the {served} stream:"),
                    L("1 出 1 进, 同一 slot; 另一方向不下环也不注入", "1 out, 1 in, same slot; the other direction is not ejected or injected")):
            for ln in wrap_text(txt, P_FS, 860):
                S.text(cx, yy, ln, anchor="middle", kind="text")
                last_y = max(last_y, yy)
                yy += 28
    y = max(oy + 470, last_y + 45)
    bullets = [
        L("两个 toml (port_ChangeRing_cc / _cw) 只差 [dat] l1SwapDirection: cc = 0 → CC 方向, cw = 1 → CW 方向; 其余相同 (l1SwapEn = true, 阈值 6 / 8, dat maxSplitNum = 1, req/rsp/snp maxSplitNum = 2).",
          "The two tomls (port_ChangeRing_cc / _cw) differ only in [dat] l1SwapDirection: cc = 0 → CC direction, cw = 1 → CW direction; everything else is identical "
          "(l1SwapEn = true, thresholds 6 / 8, dat maxSplitNum = 1, req/rsp/snp maxSplitNum = 2)."),
        L("正常状态: cc 与 cw 行为完全相同, 两个方向都可注入 / 下环.",
          "Normal state: cc and cw behave identically; both directions can inject / eject."),
        L("进入 L1 swap: 出口缓冲带 credit 的空槽 < 6; 退出: > 8 — TNetworkInterfaceBase::updateSwapState.",
          "Enter L1 swap: free output-buffer slots (with credit) < 6; exit: > 8 — TNetworkInterfaceBase::updateSwapState."),
        L("swap 期间 Dat (maxSplitNum = 1): 只接收该方向来的 flit 下环 (TCsHighWay.cpp), 并且只在该方向有 flit 正在本 CS 下环时, 把自己的 flit 换进同一个 slot (TNetworkInterfaceBase.cpp m_hasOutputFlit): 1 出 1 进.",
          "During swap, Dat (maxSplitNum = 1): only flits arriving from that direction are accepted for ejection (TCsHighWay.cpp), and the bridge injects its own flit "
          "only into the slot of a flit that is being ejected at this CS in that direction (TNetworkInterfaceBase.cpp m_hasOutputFlit): 1 out, 1 in."),
        L("Req / Rsp / Snp (maxSplitNum = 2): l1SwapDirection 默认 = 2 (双向 swap, TPortConfig 断言), cc 与 cw 在这三类通道上没有区别.",
          "Req / Rsp / Snp (maxSplitNum = 2): l1SwapDirection defaults to 2 (bidirectional swap, asserted in TPortConfig), so cc and cw are identical on these three channels."),
        L("每对 H–V 环恰有 1 个 cc + 1 个 cw (脚本已断言) → 拥塞时一个桥服务 CC 流, 另一个桥服务 CW 流.",
          "Every H–V ring pair has exactly 1 cc + 1 cw (asserted by the script) → under congestion one bridge serves the CC stream and the other serves the CW stream."),
    ]
    for s in bullets:
        y = S.para(S.x0, y, s, bullet=True)
    return y


def draw_side_column(svg, x0, rbrg, devices, nodes3):
    S = Side(svg, x0, COL_W)
    panels = []
    y = 40.0
    for name, fn in (("3DIO attach-point comparison", lambda yy: side_panel1(S, yy, nodes3)),
                     ("UP vs DOWN", lambda yy: side_panel2(S, yy, rbrg, devices)),
                     ("RBRG-cc vs cw", lambda yy: side_panel3(S, yy))):
        y_end = fn(y)
        panels.append((name, (x0, y, COL_W, y_end - y)))
        if name != "RBRG-cc vs cw":
            svg.line("panel", x0, y_end + P_PANEL_GAP / 2, x0 + COL_W, y_end + P_PANEL_GAP / 2, "#c9d1d9", 2)
        y = y_end + P_PANEL_GAP
    bottom = y - P_PANEL_GAP + 20
    # ---- self-checks: nothing overlaps inside the column
    texts = [(k, bb, t) for k, bb, t in S.items if k in ("title", "label", "note", "text", "bullet", "btxt")]
    for i, (k1, b1, t1) in enumerate(texts):
        for k2, b2, t2 in texts[i + 1:]:
            check(not overlap(b1, b2, 0.0), f"column text overlap: {t1!r} / {t2!r}")
    blocks = [(bb, t) for k, bb, t in S.items if k == "fp3d"]
    check(len(blocks) == 48, f"{len(blocks)} floorplan blocks drawn")
    for i, (b1, t1) in enumerate(blocks):
        for b2, t2 in blocks[i + 1:]:
            check(not overlap(b1, b2, 4.0), f"floorplan blocks #{t1} / #{t2} overlap")
    for bb, t in blocks:
        for k, b2, t2 in S.items:
            if k in ("label", "title", "cross", "note", "bullet", "text"):
                check(not overlap(bb, b2, 0.0), f"floorplan block #{t} overlaps {k} {t2!r}")
    return panels, bottom, S


def _inside(a, b):
    return b[0] - 0.5 <= a[0] and a[2] <= b[2] + 0.5 and b[1] - 0.5 <= a[1] and a[3] <= b[3] + 0.5


def fig1(rbrg, devices, facts, lay, pg, links, tdio):
    W, H = lay.W, lay.H
    plane_of = facts["plane_of"]
    svg = Svg(W, H)
    if LANG == "en":
        svg.root_attrs = ' xml:lang="en" lang="en" role="img" aria-label="Bottom die 0 NoC topology (Figure 1, English)"'
        svg.title = "Bottom die 0 NoC topology (Figure 1, English)"
    placer = Placer(W, H)
    nodes3 = three_dio_nodes(devices, tdio)
    ring_col = {r: PLANE_COL[(plane_of[r], "H" if r in H_RINGS else "V")] for r in range(28)}
    occ_r = {(b["h_ring"], b["h_cs"]) for b in rbrg} | {(b["v_ring"], b["v_cs"]) for b in rbrg}
    occ_d = {(a["ring"], a["cs"]) for d in devices for a in d["attach"]}
    special = occ_r | occ_d

    # ---------------- CS squares
    cs_box = {}
    for ring in range(28):
        for cs in range(CSN[ring]):
            x, y = lay.xy(ring, cs)
            half = CS_HALF_BIG if (ring, cs) in special else CS_HALF
            cs_box[(ring, cs)] = (x, y, half)

    # ---------------- RBRG bridges + stubs
    bridges, stubs = [], []
    for b in rbrg:
        h, hc, v, vc = b["h_ring"], b["h_cs"], b["v_ring"], b["v_cs"]
        xh, yh = lay.xy(h, hc)
        xv, yv = lay.xy(v, vc)
        cx, cy = (xh + xv) / 2, (yh + yv) / 2
        bridges.append(dict(b=b, cx=cx, cy=cy))
        ref = f"{h}:{hc}-{v}:{vc}"
        stubs.append(dict(owner="rbrg", ref=ref, to=(h, hc), side="UP", pts=[(cx, cy), (xh, yh)], col="#555555", own=("b", ref)))
        stubs.append(dict(owner="rbrg", ref=ref, to=(v, vc), side="UP", pts=[(cx, cy), (xv, yv)], col="#555555", own=("b", ref)))

    # ---------------- device nodes + stubs
    nodes = []

    def pair_key(ring):
        return ("H", ring // 2) if ring in H_RINGS else ("V", col_of(ring))

    cross = []
    for d in devices:
        t, at = d["type"], d["attach"]
        if t == "D2D_SLLC":
            continue
        check(len(at) == 2, f"{d['port']}: expected 1x2")
        same_pair = pair_key(at[0]["ring"]) == pair_key(at[1]["ring"])
        if t != "D2U_SLLC":
            check(same_pair and at[0]["cs"] == at[1]["cs"] and all(a["side"] == "UP" for a in at), f"{d['port']}: not a UP twin-pair device at one CS index")
        if same_pair:
            check(at[0]["cs"] == at[1]["cs"] and at[0]["ring"] ^ 1 == at[1]["ring"], f"{d['port']}: twin attaches differ")
            p0, p1 = lay.xy(at[0]["ring"], at[0]["cs"]), lay.xy(at[1]["ring"], at[1]["cs"])
            nx, ny = (p0[0] + p1[0]) / 2, (p0[1] + p1[1]) / 2
            nodes.append(dict(d=d, x=nx, y=ny, r=NODE_R[t], col=DEV_COL[t], kind="twin"))
            for a, p in zip(at, (p0, p1)):
                stubs.append(dict(owner="dev", ref=d["port"], to=(a["ring"], a["cs"]), side=a["side"], pts=[(nx, ny), p],
                                  col=DEV_COL[t], own=("n", d["port"])))
        else:
            check(t == "D2U_SLLC", f"{d['port']}: cross-pair non-D2U")
            cross.append(d)
    # D2D (1x1)
    for d in devices:
        if d["type"] != "D2D_SLLC":
            continue
        a = d["attach"][0]
        ring, cs = a["ring"], a["cs"]
        check(cs in (0, CSN[ring] - 1) and a["side"] == "UP", f"{d['port']}: D2D position")
        xs, ys = lay.xy(ring, cs)
        left = (cs == 0)
        check(lane_of(ring, cs) == ("A" if left else "B"), "D2D lane")
        outer = lay.tier[ring] == "outer"
        sgn = -1 if (left == outer) else 1
        nx = xs + sgn * D2D_OFF
        col = PG_COL if int(d["port"], 16) in pg[0] else DEV_COL["D2D_SLLC"]
        nodes.append(dict(d=d, x=nx, y=ys, r=NODE_R["D2D_SLLC"], col=col, kind="d2d_out" if outer else "d2d_in", sgn=sgn))
        stubs.append(dict(owner="dev", ref=d["port"], to=(ring, cs), side="UP", pts=[(nx, ys), (xs, ys)], col=col, own=("n", d["port"])))
    # D2U across two adjacent V pairs: node on a row below the bundles (two staggered levels).
    #   OUTER-lane CS: 24 px horizontally outward (away from the bundle centre), then straight down to the row.
    #   INNER-lane CS: 20 px horizontally into the bundle interior, then straight down (inner arc + outer arc = 2 crossings).
    plan = []
    for d in cross:
        a1, a2 = sorted(d["attach"], key=lambda a: a["ring"])
        check(col_of(a2["ring"]) == col_of(a1["ring"]) + 1, f"{d['port']}: cross D2U not on adjacent V pairs")
        for a in (a1, a2):
            check(lane_of(a["ring"], a["cs"]) == "A", "D2U cross attach lane")
        plan.append((d, a1, a2))

    def d2u_drop(a):
        X = lay.Xc[col_of(a["ring"])]
        return ("out", X - RO - D2U_OUT) if lay.tier[a["ring"]] == "outer" else ("in", X - HI + D2U_IN)

    spans = sorted(((d2u_drop(a1)[1], d2u_drop(a2)[1], d["port"]) for d, a1, a2 in plan))
    level_of, level_end = {}, []
    for lo, hi, port in spans:
        check(lo < hi, f"{port}: drops not left-to-right")
        for lv, end in enumerate(level_end):
            if end + 40 < lo:
                level_of[port], level_end[lv] = lv, hi
                break
        else:
            level_of[port] = len(level_end)
            level_end.append(hi)
    check(len(level_end) <= 2, f"D2U row needs {len(level_end)} levels")
    ylev = [lay.y_row, lay.y_row + ROW_LEVEL_GAP]
    drops = {}
    for d, a1, a2 in plan:
        for a in (a1, a2):
            drops[(d["port"], a["ring"])] = d2u_drop(a)
    # node x: next to the attach whose neighbourhood (label zone) is not crossed by verticals of devices on a deeper level
    def crossed(nx, lv, port):
        for d, a1, a2 in plan:
            if d["port"] == port or level_of[d["port"]] <= lv:
                continue
            for a in (a1, a2):
                if abs(drops[(d["port"], a["ring"])][1] - nx) < 90:
                    return True
        return False
    for d, a1, a2 in plan:
        port, lv = d["port"], level_of[d["port"]]
        d1, d2 = drops[(port, a1["ring"])][1], drops[(port, a2["ring"])][1]
        cand = [d2 - 70, d1 + 70]
        nx = next((c for c in cand if not crossed(c, lv, port)), cand[0])
        ny = ylev[lv]
        nodes.append(dict(d=d, x=nx, y=ny, r=NODE_R["D2U_SLLC"], col=DEV_COL["D2U_SLLC"], kind="cross", level=lv))
        for a in (a1, a2):
            kind, drop = drops[(port, a["ring"])]
            xs, ys = lay.xy(a["ring"], a["cs"])
            pts = [(nx, ny), (drop, ny), (drop, ys), (xs, ys)]
            stubs.append(dict(owner="dev", ref=port, to=(a["ring"], a["cs"]), side=a["side"], pts=pts,
                              col=DEV_COL["D2U_SLLC"], own=("n", port), d2u=kind))
    check(len(nodes) == 235, f"device nodes {len(nodes)}")
    check(len(stubs) == 822, f"stubs {len(stubs)}")

    # ---------------- obstacle registry (geometry + label boxes)
    items = {}                    # key -> bbox of every solid object
    for (ring, cs), (x, y, half) in cs_box.items():
        items[("cs", ring, cs)] = (x - half, y - half, x + half, y + half)
    for br in bridges:
        b = br["b"]
        items[("b", f"{b['h_ring']}:{b['h_cs']}-{b['v_ring']}:{b['v_cs']}")] = (
            br["cx"] - RBRG_W / 2, br["cy"] - RBRG_HT / 2, br["cx"] + RBRG_W / 2, br["cy"] + RBRG_HT / 2)
    for n in nodes:
        items[("n", n["d"]["port"])] = (n["x"] - n["r"], n["y"] - n["r"], n["x"] + n["r"], n["y"] + n["r"])
    solid = [(k, bb) for k, bb in items.items()]

    # ---- (1) no two of {CS squares, bridge boxes, device nodes} overlap
    g_items = Grid()
    for k, bb in solid:
        g_items.add(k, bb)
    n_pairs = 0
    for k, bb in solid:
        for k2, bb2 in g_items.query(bb).items():
            if k2 != k and k < k2:
                n_pairs += 1
                check(not overlap(bb, bb2, 1.0), f"overlap {k} {k2} {bb} {bb2}")

    # ---- (2) no device node / bridge box overlaps a lane line
    lane_seg = []
    for ln in lay.lanes:
        if ln["orient"] == "H":
            lane_seg.append((("lane", ln["ring"], ln["lane"]), (ln["lo"], ln["c"]), (ln["hi"], ln["c"])))
        else:
            lane_seg.append((("lane", ln["ring"], ln["lane"]), (ln["c"], ln["lo"]), (ln["c"], ln["hi"])))
    arc_poly = []
    for a in lay.arcs:
        pts = lay.arc_points(a)
        arc_poly.append((("arc", a["ring"], a["end"]), pts))
    seg_cells = collections.defaultdict(list)
    for key in [(k, p, q) for k, p, q in lane_seg] + [(k, p, q) for k, pts in arc_poly for p, q in zip(pts, pts[1:])]:
        k, p, q = key
        bb = (min(p[0], q[0]) - 1, min(p[1], q[1]) - 1, max(p[0], q[0]) + 1, max(p[1], q[1]) + 1)
        for gx in range(int(bb[0] // 64), int(bb[2] // 64) + 1):
            for gy in range(int(bb[1] // 64), int(bb[3] // 64) + 1):
                seg_cells[(gx, gy)].append(key)

    def near_segs(bb):
        out = {}
        for gx in range(int(bb[0] // 64), int(bb[2] // 64) + 1):
            for gy in range(int(bb[1] // 64), int(bb[3] // 64) + 1):
                for key in seg_cells.get((gx, gy), ()):
                    out[(key[0], key[1], key[2])] = key
        return list(out.values())

    for k, bb in solid:
        if k[0] == "cs":
            continue
        infl = (bb[0] - LANE_SW / 2 - 1, bb[1] - LANE_SW / 2 - 1, bb[2] + LANE_SW / 2 + 1, bb[3] + LANE_SW / 2 + 1)
        for lk, p, q in near_segs(infl):
            check(not seg_rect(p, q, infl), f"{k} bbox {bb} overlaps lane/arc {lk}")

    # ---- (3) stub lane crossings
    lane_cross = {}
    for s in stubs:
        end = s["pts"][-1]
        crossed = set()
        for p, q in zip(s["pts"], s["pts"][1:]):
            bb = (min(p[0], q[0]) - 1, min(p[1], q[1]) - 1, max(p[0], q[0]) + 1, max(p[1], q[1]) + 1)
            for lk, lp, lq in near_segs(bb):
                pt = seg_inter(p, q, lp, lq)
                if pt is None:
                    # collinear run along a lane straight
                    if lk[0] == "lane" and abs(p[0] - q[0]) < 1e-9 and abs(lp[0] - lq[0]) < 1e-9 and abs(p[0] - lp[0]) < 1.0:
                        check(min(max(p[1], q[1]), max(lp[1], lq[1])) - max(min(p[1], q[1]), min(lp[1], lq[1])) < 2.0, f"stub {s['ref']} runs along lane {lk}")
                    if lk[0] == "lane" and abs(p[1] - q[1]) < 1e-9 and abs(lp[1] - lq[1]) < 1e-9 and abs(p[1] - lp[1]) < 1.0:
                        check(min(max(p[0], q[0]), max(lp[0], lq[0])) - max(min(p[0], q[0]), min(lp[0], lq[0])) < 2.0, f"stub {s['ref']} runs along lane {lk}")
                    continue
                if math.hypot(pt[0] - end[0], pt[1] - end[1]) < 1.0:
                    continue                       # the stub's own CS sits on its lane
                crossed.add((lk, round(pt[0] / 2), round(pt[1] / 2)))      # arc vertices are hit twice: dedupe
        n_cross = len({(k[0], k[1], k[2]) for k, _, _ in crossed})   # one crossing per distinct lane / arc
        s["cross"] = n_cross
        lane_cross[(s["owner"], s["ref"], s["to"])] = n_cross
    for s in stubs:
        if s["owner"] == "dev" and any(n["d"]["port"] == s["ref"] and n["kind"] == "cross" for n in nodes):
            check(s["cross"] <= 2, f"D2U stub {s['ref']} crosses {s['cross']} lanes")
        else:
            check(s["cross"] == 0, f"stub {s['owner']} {s['ref']} -> {s['to']} crosses {s['cross']} lanes")
    max_d2u_cross = max([s["cross"] for s in stubs if any(n["d"]["port"] == s["ref"] and n["kind"] == "cross" for n in nodes)] or [0])
    n_d2u_cross_total = sum(s["cross"] for s in stubs if any(n["d"]["port"] == s["ref"] and n["kind"] == "cross" for n in nodes))

    # ---------------- ring labels (fixed positions)
    labels = []        # (layer, lines[(text, colour)], x, ybase0, anchor)
    for r in range(6):
        pair = H_PAIRS[r]
        ln = ring_pair_lines("H", pair, lay.tier)
        yc = lay.Yc[r]
        for side in ("L", "R"):
            x = lay.x_l - RO - 22 if side == "L" else lay.x_r + RO + 22
            anchor = "end" if side == "L" else "start"
            labels.append((ln, x, yc, anchor))
    for j in range(8):
        pair = V_PAIRS[j]
        ln = ring_pair_lines("V", pair, lay.tier)
        labels.append((ln, lay.Xc[j], lay.y_top - RO - 38, "middle"))
        # bottom label sits right of the column centre: D2U stubs drop through the interior at X-20 / outside at X-132
        xb = lay.Xc[j] + max(tw(t, 14) for t, _ in ln) / 2 + 12
        labels.append((ln, xb, lay.y_bot + RO + 20, "middle"))
    ring_label_boxes = []
    for ln, x, y, anchor in labels:
        w = max(tw(t, 14) for t, _ in ln)
        for k, (t, ring) in enumerate(ln):
            if anchor == "middle":
                yb = y + 18 * k + 16
            else:
                yb = y - 4 + 18 * k - 9 * (len(ln) - 2)
            x0 = {"end": x - w, "start": x, "middle": x - w / 2}[anchor]
            svg.text("labels", x, yb, t, fs=14, anchor=anchor, fill=ring_col[ring], weight="bold", halo=True)
            bb = (x0, yb - 14, x0 + w, yb + 4)
            placer.add_box(bb)
            ring_label_boxes.append(bb)

    # ---- (4) stubs do not touch other solid objects / ring labels
    for s in stubs:
        for p, q in zip(s["pts"], s["pts"][1:]):
            bb = (min(p[0], q[0]) - 1, min(p[1], q[1]) - 1, max(p[0], q[0]) + 1, max(p[1], q[1]) + 1)
            for k2, bb2 in g_items.query(bb).items():
                if k2 == s["own"] or k2 == ("cs", s["to"][0], s["to"][1]):
                    continue
                r2 = (bb2[0] + 0.5, bb2[1] + 0.5, bb2[2] - 0.5, bb2[3] - 0.5)
                check(not seg_rect(p, q, r2), f"stub {s['owner']} {s['ref']} -> {s['to']} hits {k2}")
            for rb in ring_label_boxes:
                check(not seg_rect(p, q, rb), f"stub {s['ref']} crosses a ring label")

    # ---------------- register obstacles for the label placer
    for ln in lay.lanes:
        if ln["orient"] == "H":
            placer.add_box((ln["lo"], ln["c"] - 1.6, ln["hi"], ln["c"] + 1.6))
        else:
            placer.add_box((ln["c"] - 1.6, ln["lo"], ln["c"] + 1.6, ln["hi"]))
    for k, pts in arc_poly:
        for p, q in zip(pts, pts[1:]):
            placer.add_seg(p, q, 1.6)
    for k, bb in solid:
        placer.add_box((bb[0] - 1, bb[1] - 1, bb[2] + 1, bb[3] + 1))
    for s in stubs:
        for p, q in zip(s["pts"], s["pts"][1:]):
            placer.add_seg(p, q, D2U_CLEAR if s.get("d2u") else 1.6)

    # ---------------- per-cell CS index labels (one for the H side, one for the V side)
    cs_grid = Grid()
    for (ring, cs), (x, y, half) in cs_box.items():
        cs_grid.add(("cs", ring, cs), (x - half, y - half, x + half, y + half))

    def rdist(b, r):
        return math.hypot(max(r[0] - b[2], b[0] - r[2], 0.0), max(r[1] - b[3], b[1] - r[3], 0.0))

    def cs_rule(box, tpt, own, margin=0.01):
        """label must be closer to the CS squares it describes than to any other CS square (box, text anchor, box centre)."""
        ctr = ((box[0] + box[2]) / 2, (box[1] + box[3]) / 2)
        near = cs_grid.query((box[0] - 60, box[1] - 60, box[2] + 60, box[3] + 60))
        own_bb = [cs_grid.query((cs_box[k[1:]][0] - 1, cs_box[k[1:]][1] - 1, cs_box[k[1:]][0] + 1, cs_box[k[1:]][1] + 1))[k] for k in own]
        for probe in (box, (tpt[0], tpt[1], tpt[0], tpt[1]), (ctr[0], ctr[1], ctr[0], ctr[1])):
            d_own = min(rdist(probe, r) for r in own_bb)
            d_oth = min([rdist(probe, bb) for k, bb in near.items() if k not in own] or [1e9])
            if not d_own < d_oth - margin:
                return False
        return min(rdist(box, r) for r in own_bb) <= CSL_MAX

    def cands_h(cx, edge_y, side, w, h):
        c = []
        for dy in (0, 4, 8, 12, 18, 24):
            for dx in (0, 8, -8, 16, -16, 24, -24, 32, -32):
                c.append((dy + 0.7 * abs(dx), cx - w / 2 + dx, edge_y - h - dy if side == "U" else edge_y + dy))
        c.sort(key=lambda t: t[0])
        return [(x0, y0, cost > 12) for cost, x0, y0 in c]

    def cands_v(cy, edge_x, side, w, h):
        c = []
        for dy in (0, 5, -5, 10, -10, 15, -15, 20, -20, 25, -25):
            for dx in (0, 6, 12, 20):
                c.append((abs(dy) + 0.6 * dx, edge_x - w - dx if side == "L" else edge_x + dx, cy - h / 2 + dy))
        c.sort(key=lambda t: t[0])
        return [(x0, y0, cost > 12) for cost, x0, y0 in c]

    cs_label_meta = []
    for key in sorted(lay.cells):
        r, j, hl, vl = key
        b0 = lay.cells[key][0]
        X, Y = lay.Xc[j], lay.Yc[r]
        outer_h = [x for x in H_PAIRS[r] if lay.tier[x] == "outer"][0]
        outer_v = [x for x in V_PAIRS[j] if lay.tier[x] == "outer"][0]
        for kind in ("H", "V"):
            if kind == "H":
                ring, cs = b0["h_ring"], b0["h_cs"]
                own = [("cs", ring, cs), ("cs", ring ^ 1, cs)]
                pr = outer_h
            else:
                ring, cs = b0["v_ring"], b0["v_cs"]
                own = [("cs", ring, cs), ("cs", ring ^ 1, cs)]
                pr = outer_v
            (x1, y1, _), (x2, y2, _) = cs_box[own[0][1:]], cs_box[own[1][1:]]
            ax, ay = (x1 + x2) / 2, (y1 + y2) / 2
            lines = [f"cs{cs}"]
            w, h = placer.dims(lines, 10)
            if kind == "H":
                yo = Y + (-RO if hl == "A" else RO)
                side = "U" if hl == "A" else "D"
                cands = cands_h(ax, yo + (-6 if hl == "A" else 6), side, w, h)
                align = "middle"
                anchor = (ax, yo)
            else:
                xo = X + (-RO if vl == "A" else RO)
                side = "L" if vl == "A" else "R"
                cands = cands_v(ay, xo + (-7 if vl == "A" else 7), side, w, h)
                align = "end" if vl == "A" else "start"
                anchor = (xo, ay)

            def tpt_of(b, align=align):
                return ({"start": b[0], "end": b[2], "middle": (b[0] + b[2]) / 2}[align], b[3] - 3)

            tag = f"{kind}cs{key}"
            attrs = (f'data-kind="cslabel" data-ring="{pr}" data-cs="{cs}" data-ax="{f1(ax)}" data-ay="{f1(ay)}" '
                     f'data-side="{kind}"')
            placer.put(svg, "cslabels", lines, 10, cands, anchor, align=align, color="#6b6b6b", tag=tag, attrs=attrs,
                       ok=lambda b, own=own, tpt_of=tpt_of: cs_rule(b, tpt_of(b), own))
            cs_label_meta.append((tag, own, tpt_of, kind))

    # ---------------- device labels
    def dev_label(d):
        at = d["attach"]
        cs = "/".join(f"{a['cs']}{'D' if a['side'] == 'DOWN' else ''}" for a in at)
        if len(at) == 2 and at[0]["cs"] == at[1]["cs"] and at[0]["side"] == at[1]["side"]:
            cs = f"{at[0]['cs']}{'D' if at[0]['side'] == 'DOWN' else ''}"
        base = f"{d['port']}@{cs}"
        p = int(d["port"], 16)
        if d["type"] == "3DIO":
            return [f"3D#{(p - 0x100) // 2} {base} T{tdio[(p - 0x100) // 2][0]}"]
        if d["type"] == "D2D_SLLC":
            return [f"{d['port']} PG" if p in pg[0] else f"{d['port']} →s{links[p]}"]
        if d["type"] == "D2U_SLLC":
            return [f"{base} ->IO14"]
        return [base]

    node_grid = Grid()
    for n in nodes:
        node_grid.add(("n", n["d"]["port"]), items[("n", n["d"]["port"])])

    def node_rule(port, fs=11, nlines=1):
        """label is unambiguous: own gap <= 6px or <= 0.8 x the gap to the nearest other node (gap = text box -> node edge)."""
        own_n = [n for n in nodes if n["d"]["port"] == port][0]

        def gap(b, n):
            return max(0.0, math.hypot(max(b[0] - n["x"], 0, n["x"] - b[2]), max(b[1] - n["y"], 0, n["y"] - b[3])) - n["r"])

        def ok(b):
            vb = (b[0], b[1] + fs + 2 - 3 - 0.8 * fs, b[2], b[1] + nlines * (fs + 2) - 3 + 0.2 * fs)   # glyph box (baseline based)
            own = gap(vb, own_n)
            near = [m for m in nodes if m is not own_n and abs(m["x"] - vb[0]) < 400 and abs(m["y"] - vb[1]) < 400]
            other = min([gap(vb, m) for m in near] or [1e9])
            return own <= 5.5 or own <= 0.78 * other
        return ok

    def put_dev(n, lines, fs, cands, align, col, strict_only=False):
        port = n["d"]["port"]
        attrs = f'data-kind="devlabel" data-ref="{port}"'
        return placer.put(svg, "devlabels", lines, fs, cands, (n["x"], n["y"]), align=align, color=col, tag=port,
                          ok=node_rule(port, fs, len(lines)), attrs=attrs, leader_ref=port, strict_only=strict_only)

    priority = {"STARS": 0, "D2D_SLLC": 1, "D2U_SLLC": 2, "3DIO": 3, "HA": 4}
    for n in sorted(nodes, key=lambda n: (priority[n["d"]["type"]], n["d"]["line"])):
        d = n["d"]
        t = d["type"]
        lines = dev_label(d)
        col = TXT_COL[t]
        if n["kind"] == "d2d_in":
            # inner-ring D2D: two short lines directly beside the triangle, on the side opposite its stub (inside the interior)
            lines = lines[0].split(" ", 1)
            w, h = placer.dims(lines, 10.5)
            toward = n["sgn"]                                    # the node sits on the sgn side of its CS; its stub points back to the CS, the label goes further in
            x0 = n["x"] + (n["r"] + 3 if toward > 0 else -(n["r"] + 3) - w)
            put_dev(n, lines, 10.5, [(x0, n["y"] - h / 2, False)], "start" if toward > 0 else "end", col)
            continue
        if n["kind"] == "d2d_out":
            w, h = placer.dims(lines, 11)
            side = "L" if n["sgn"] < 0 else "R"
            edge = n["x"] + (-(n["r"] + 5) if side == "L" else (n["r"] + 5))
            put_dev(n, lines, 11, side_cands(n["y"], w, h, side, edge), "end" if side == "L" else "start", col)
            continue
        if n["kind"] == "cross":
            w, h = placer.dims(lines, 11)
            ey = n["y"] + n["r"] + 6
            put_dev(n, lines, 11, vert_cands(n["x"], w, h, "D", ey), "start", col)
            continue
        a0 = d["attach"][0]
        ring = a0["ring"]
        lane = lane_of(ring, a0["cs"])
        w, h = placer.dims(lines, 11)
        if ring in V_RINGS:
            X = lay.Xc[col_of(ring)]
            side = "L" if lane == "A" else "R"
            edge = X + (-RO - 9 if side == "L" else RO + 9)
            res = put_dev(n, lines, 11, side_cands(n["y"], w, h, side, edge), "end" if side == "L" else "start", col,
                          strict_only=(t == "D2U_SLLC"))
            if res is None:
                # no unambiguous spot outside the bundle: two short lines inside the interior, right beside the inner lane
                lines2 = [lines[0].split(" ")[0], "->IO14"]
                w2, h2 = placer.dims(lines2, 11)
                inner = X + (-HI if side == "L" else HI)
                x0 = inner + 10 if side == "L" else inner - 10 - w2     # clears the inner lane's own CS square
                put_dev(n, lines2, 11, [(x0, n["y"] - h2 / 2, False)], "start" if side == "L" else "end", col)
        else:
            Y = lay.Yc[ring // 2]
            side = "U" if lane == "A" else "D"
            edge = Y + (-RO - 9 if side == "U" else RO + 9)
            put_dev(n, lines, 11, vert_cands(n["x"], w, h, side, edge), "start", col)

    # ---------------- label self-checks
    lab_by_tag = collections.defaultdict(list)
    for lb in placer.labels:
        lab_by_tag[lb["tag"]].append(lb)
    # (a) every cell CS-index label is closer to its own CS squares than to any other CS square
    cs_max_d, cs_leaders = 0.0, 0
    for tag, own, tpt_of, kind in cs_label_meta:
        (lb,) = lab_by_tag[tag]
        check(cs_rule(lb["box"], tpt_of(lb["box"]), own), f"cell label {tag}: not nearest to its own CS squares / farther than {CSL_MAX}px")
        cs_max_d = max(cs_max_d, min(rdist(lb["box"], items[o]) for o in own))
        cs_leaders += lb["leader"]
    check(len(cs_label_meta) == 192, f"cell labels {len(cs_label_meta)}")
    # (b) every device label: nearest device node is its own, or a leader line connects them
    dev_leaders = 0
    for n in nodes:
        port = n["d"]["port"]
        (lb,) = lab_by_tag[port]
        ok_near = node_rule(port)(lb["box"])
        check(ok_near or lb["leader"], f"device label {port}: nearest node is not its own and no leader line")
        dev_leaders += lb["leader"]
    # (c) D2U cross-pair routing rules
    label_boxes = [(lb["tag"], lb["box"]) for lb in placer.labels] + [("ring", rb) for rb in ring_label_boxes]
    other_stub_segs = []
    for s in stubs:
        for p, q in zip(s["pts"], s["pts"][1:]):
            other_stub_segs.append((s["ref"], s["owner"], p, q))
    d2u_stubs = [s for s in stubs if s.get("d2u")]
    check(len(d2u_stubs) == 2 * len(cross), "D2U cross stub count")
    for s in d2u_stubs:
        pts = s["pts"]
        check(len(pts) == 4, "D2U stub shape")
        (nx, ny), (dx_, dy_), (hx, hy), (cx_, cy_) = pts
        out = s["d2u"] == "out"
        # first segment from the CS: horizontal, outward 24 / inward 20; second: straight down to the row; third: horizontal to the node
        check(abs(hy - cy_) < 1e-9 and abs(abs(hx - cx_) - (D2U_OUT if out else D2U_IN)) < 1e-9, f"{s['ref']}: first segment")
        check((hx < cx_) == out, f"{s['ref']}: first segment direction (outer = away from bundle centre, inner = towards it)")
        check(abs(hx - dx_) < 1e-9 and dy_ > hy, f"{s['ref']}: second segment not straight down")
        check(abs(dy_ - ny) < 1e-9, f"{s['ref']}: row segment")
        check(s["cross"] == (0 if out else 2), f"{s['ref']}: {s['cross']} lane crossings for a {'outer' if out else 'inner'}-lane CS")
        for p, q in zip(pts, pts[1:]):
            for k2, bb2 in items.items():
                if k2 == s["own"] or k2 == ("cs", s["to"][0], s["to"][1]):
                    continue
                if abs(bb2[0] - min(p[0], q[0])) > 800 and abs(bb2[2] - max(p[0], q[0])) > 800:
                    pass
                r2 = (bb2[0] - D2U_CLEAR, bb2[1] - D2U_CLEAR, bb2[2] + D2U_CLEAR, bb2[3] + D2U_CLEAR)
                check(not seg_rect(p, q, r2), f"D2U stub {s['ref']}->{s['to']} within {D2U_CLEAR}px of {k2}")
            for tg, bx in label_boxes:
                if tg == s["ref"]:
                    continue
                r2 = (bx[0] - D2U_CLEAR, bx[1] - D2U_CLEAR, bx[2] + D2U_CLEAR, bx[3] + D2U_CLEAR)
                check(not seg_rect(p, q, r2), f"D2U stub {s['ref']}->{s['to']} within {D2U_CLEAR}px of label {tg}")
            for ref2, ow2, p2, q2 in other_stub_segs:
                if ref2 == s["ref"]:
                    continue
                for ax_ in (0, 1):
                    if abs(p[1 - ax_] - q[1 - ax_]) < 1e-9 and abs(p2[1 - ax_] - q2[1 - ax_]) < 1e-9:   # both run along axis ax_
                        if abs(p[1 - ax_] - p2[1 - ax_]) < PAR_CLEAR:
                            ov = min(max(p[ax_], q[ax_]), max(p2[ax_], q2[ax_])) - max(min(p[ax_], q[ax_]), min(p2[ax_], q2[ax_]))
                            check(ov <= 0.5, f"D2U stub {s['ref']} runs parallel to stub of {ref2} closer than {PAR_CLEAR}px")
    for lv in range(2):
        segs = sorted((min(s["pts"][0][0], s["pts"][1][0]), max(s["pts"][0][0], s["pts"][1][0]))
                      for s in d2u_stubs if abs(s["pts"][0][1] - ylev[lv]) < 1e-9)
        # (the two stubs of one device meet at its node; devices on one level must not overlap)
        by_dev = collections.defaultdict(list)
        for s in d2u_stubs:
            if abs(s["pts"][0][1] - ylev[lv]) < 1e-9:
                by_dev[s["ref"]].append(s["pts"])
        ext = sorted((min(min(p[0][0], p[1][0]) for p in v), max(max(p[0][0], p[1][0]) for p in v)) for v in by_dev.values())
        check(all(b[0] - a[1] >= 40 for a, b in zip(ext, ext[1:])), f"D2U row level {lv}: device spans overlap {ext}")
    d2u_levels_used = sorted(set(level_of.values()))

    # ---------------- draw
    for ln in lay.lanes:
        col = ring_col[ln["ring"]]
        a, b = ln["lo"], ln["hi"]
        if ln["orient"] == "H":
            ex = f'x1="{f1(a)}" y1="{f1(ln["c"])}" x2="{f1(b)}" y2="{f1(ln["c"])}"'
            cdir = "+x" if ln["lane"] == "A" else "-x"
        else:
            ex = f'x1="{f1(ln["c"])}" y1="{f1(a)}" x2="{f1(ln["c"])}" y2="{f1(b)}"'
            cdir = "+y" if ln["lane"] == "A" else "-y"
        svg.add("lanes", f'<line data-kind="lane" data-ring="{ln["ring"]}" data-lane="{ln["lane"]}" data-tier="{ln["tier"]}" '
                         f'data-cs-dir="{cdir}" {ex} stroke="{col}" stroke-width="{LANE_SW}"/>')
    for a in lay.arcs:
        col = ring_col[a["ring"]]
        r = a["r"]
        cx, cy = a["cx"], a["cy"]
        if a["orient"] == "V":
            if a["end"] == "wrap":
                d_ = f"M {f1(cx + r)},{f1(cy)} A {f1(r)},{f1(r)} 0 0 0 {f1(cx - r)},{f1(cy)}"
            else:
                d_ = f"M {f1(cx - r)},{f1(cy)} A {f1(r)},{f1(r)} 0 0 0 {f1(cx + r)},{f1(cy)}"
        else:
            if a["end"] == "wrap":
                d_ = f"M {f1(cx)},{f1(cy + r)} A {f1(r)},{f1(r)} 0 0 1 {f1(cx)},{f1(cy - r)}"
            else:
                d_ = f"M {f1(cx)},{f1(cy - r)} A {f1(r)},{f1(r)} 0 0 1 {f1(cx)},{f1(cy + r)}"
        svg.add("lanes", f'<path data-kind="arc" data-ring="{a["ring"]}" data-end="{a["end"]}" data-cx="{f1(cx)}" data-cy="{f1(cy)}" '
                         f'data-r="{f1(r)}" d="{d_}" fill="none" stroke="{col}" stroke-width="{LANE_SW}"/>')
    for s in stubs:
        pts = " ".join(f"{f1(x)},{f1(y)}" for x, y in s["pts"])
        dash = ' stroke-dasharray="4 3"' if s["side"] == "DOWN" else ""
        sw = 1.4 if s["owner"] == "rbrg" else 1.7
        svg.add("stubs", f'<polyline data-kind="stub" data-owner="{s["owner"]}" data-ref="{s["ref"]}" data-to="{s["to"][0]}:{s["to"][1]}" '
                         f'data-side="{s["side"]}" points="{pts}" fill="none" stroke="{s["col"]}" stroke-width="{sw}"{dash} '
                         f'stroke-linejoin="round"/>')
    for (ring, cs), (x, y, half) in cs_box.items():
        svg.add("cs", f'<rect data-kind="cs" data-ring="{ring}" data-cs="{cs}" data-cx="{f1(x)}" data-cy="{f1(y)}" '
                      f'x="{f1(x - half)}" y="{f1(y - half)}" width="{f1(2 * half)}" height="{f1(2 * half)}" '
                      f'fill="#ffffff" stroke="{ring_col[ring]}" stroke-width="1.6"/>')
    for br in bridges:
        b = br["b"]
        cc = b["cfg"] == "cc"
        fill, stroke, tcol = ("#111111", "#111111", "#ffffff") if cc else ("#ffffff", "#111111", "#111111")
        svg.add("rbrg", f'<g data-kind="rbrg" data-h="{b["h_ring"]}:{b["h_cs"]}" data-v="{b["v_ring"]}:{b["v_cs"]}" data-cfg="{b["cfg"]}" '
                        f'data-cx="{f1(br["cx"])}" data-cy="{f1(br["cy"])}" data-w="{f1(RBRG_W)}" data-h-px="{f1(RBRG_HT)}">'
                        f'<rect x="{f1(br["cx"] - RBRG_W / 2)}" y="{f1(br["cy"] - RBRG_HT / 2)}" width="{f1(RBRG_W)}" height="{f1(RBRG_HT)}" '
                        f'rx="3" fill="{fill}" stroke="{stroke}" stroke-width="1.3"/>'
                        f'<text x="{f1(br["cx"])}" y="{f1(br["cy"] + 3.6)}" font-size="10" font-weight="bold" text-anchor="middle" fill="{tcol}">{b["cfg"]}</text></g>')
    for n in nodes:
        d = n["d"]
        extra3 = ""
        if d["type"] == "3DIO":
            p3 = int(d["port"], 16)
            extra3 = f' data-idx="{(p3 - 0x100) // 2}" data-side="{"H" if p3 % 2 == 0 else "V"}"'
        svg.add("devs", f'<g data-kind="dev" data-type="{d["type"]}" data-port="{d["port"]}" data-cx="{f1(n["x"])}" data-cy="{f1(n["y"])}" '
                        f'data-r="{f1(n["r"])}"{extra3}>{shape_marker(d["type"], n["x"], n["y"], "", n["col"])}</g>')

    # ---- 3DIO geometry in this figure: H port just beside its V-pair bundle (left for col 0..3, right for col 4..7), V port in the
    #      corridor between the two H rows of its floorplan band
    by_port = {n["d"]["port"]: n for n in nodes}
    for n3 in nodes3:
        hn, vn = by_port[n3["h_port"]], by_port[n3["v_port"]]
        c, b = n3["col"], n3["band"]
        X = lay.Xc[c]
        if c < 4:
            check(X - PX + RO < hn["x"] < X - RO, f"3DIO#{n3['idx']}: H port x={hn['x']:.0f} not just left of V pair {c} (X={X:.0f})")
        else:
            check(X + RO < hn["x"] < X + PX - RO, f"3DIO#{n3['idx']}: H port x={hn['x']:.0f} not just right of V pair {c} (X={X:.0f})")
        y_up, y_lo = lay.Yc[5 - 2 * b] + RO, lay.Yc[4 - 2 * b] - RO
        check(y_up < vn["y"] < y_lo, f"3DIO#{n3['idx']}: V port y={vn['y']:.0f} not between its band's H rows ({y_up:.0f}..{y_lo:.0f})")
        check(abs(vn["x"] - (X + (-HG if lane_of(n3["v_rings"][0], vn["d"]["attach"][0]["cs"]) == "A" else HG))) < 1e-6, f"3DIO#{n3['idx']}: V port not in a twin gap of its pair")

    draw_header(svg, rbrg, devices, facts, lay, pg, links)
    # ---- right-hand explanatory column
    col_x0 = lay.W + COL_GAP
    panels, col_bottom, side = draw_side_column(svg, col_x0, rbrg, devices, nodes3)
    check(col_x0 > lay.W + 30, "column overlaps the main figure")
    W_tot = int(math.ceil(col_x0 + COL_W + 50))
    H_tot = int(max(H, math.ceil(col_bottom + 50)))
    svg.W, svg.H = W_tot, H_tot
    svg.rect("bg", 0, 0, W_tot, H_tot, "#ffffff")
    svg.line("panel", lay.W + COL_GAP / 2, 0, lay.W + COL_GAP / 2, H_tot, "#9aa5b1", 2.5)
    order = ["bg", "lanes", "stubs", "cs", "rbrg", "devs", "cslabels", "devlabels", "labels", "header", "panel"]
    text = svg.render(order)
    n_cs = len(re.findall(r'data-kind="cs"', text))
    n_rb = len(re.findall(r'data-kind="rbrg"', text))
    nodes_by = collections.Counter(re.findall(r'data-kind="dev" data-type="([A-Z0-9_]+)"', text))
    port_type = {d["port"]: d["type"] for d in devices}
    stubs_by = collections.Counter(port_type[p] for p in re.findall(r'data-kind="stub" data-owner="dev" data-ref="([0-9a-fx]+)"', text))
    n_stub = len(re.findall(r'data-kind="stub"', text))
    n_lane = len(re.findall(r'data-kind="lane"', text))
    n_arc = len(re.findall(r'data-kind="arc"', text))
    check(n_cs == 840 and n_rb == 192 and n_stub == 822 and n_lane == 56 and n_arc == 56, f"drawn counts cs {n_cs} rbrg {n_rb} stubs {n_stub} lanes {n_lane} arcs {n_arc}")
    check(dict(nodes_by) == dict(collections.Counter(d["type"] for d in devices)), "device node count mismatch")
    check(dict(stubs_by) == {"HA": 192, "3DIO": 192, "D2D_SLLC": 32, "D2U_SLLC": 20, "STARS": 2}, f"device stubs {stubs_by}")
    check(not placer.crowded, f"label placer: {len(placer.crowded)} crowded {placer.crowded[:6]}")
    drawn = {"cs_dots": n_cs, "rbrg_markers": n_rb,
             "device_markers_by_type": {t: stubs_by[t] for t in DEV_TYPES},
             "device_nodes_by_type": {t: nodes_by[t] for t in DEV_TYPES},
             "stubs": n_stub,
             "fp3d_blocks": len(re.findall(r'data-kind="fp3d"', text))}
    check(drawn["fp3d_blocks"] == 48, "fp3d blocks")
    stats = dict(canvas=(W_tot, H_tot), panels=panels,overlap_pairs_checked=n_pairs, max_d2u_stub_lane_crossings=max_d2u_cross,
                 d2u_cross_pair_devices=len(cross), d2u_cross_total=n_d2u_cross_total, lanes=n_lane, arcs=n_arc,
                 cs_labels=len(cs_label_meta), cs_label_max_dist=cs_max_d, cs_label_leaders=cs_leaders,
                 dev_labels=len(nodes), dev_label_leaders=dev_leaders, d2u_levels=len(d2u_levels_used))
    return text, drawn, placer, stats


def draw_header(svg, rbrg, devices, facts, lay, pg, links):
    W = lay.W
    planes = facts["planes"]
    svg.rect("header", 0, 0, W, HEADER_H - 60, "#f6f8fb", "none")
    svg.text("header", 40, 62, L("底die (Bottom die 0) NoC 拓扑 — 来源 docs/bottom_manyring.csv",
                                 "Bottom die 0 NoC topology — source: docs/bottom_manyring.csv"), fs=40, weight="bold", fill="#111")
    svg.text("header", 40, 96,
             L("几何为 逻辑几何: inferred from ConnectPoint CS symmetry, not physical floorplan  ·  "
               "每个 FullRing 画成折叠闭环 (laneA = CS0..⌊(N-1)/2⌋, laneB = 其余), 两端由 wrap 链路(CS N-1→CS0)与折返(turnaround)相连",
               "Logical geometry: inferred from ConnectPoint CS symmetry, not a physical floorplan  ·  "
               "each FullRing is drawn as a folded closed loop (lane A = CS0..⌊(N-1)/2⌋, lane B = the rest), the two ends joined by "
               "the wrap link (CS N-1→CS0) and the turnaround (fold)"),
             fs=15, fill="#444")
    byn = collections.defaultdict(list)
    for r in range(28):
        byn[CSN[r]].append(r)
    cs_txt = "; ".join(f"{n}CS: " + ",".join(("H" if r in H_RINGS else "V") + str(r) for r in rs) for n, rs in sorted(byn.items()))
    cnt = collections.Counter(d["type"] for d in devices)
    d2u = [d for d in devices if d["type"] == "D2U_SLLC"]
    down = [f"{d['port']}({'+'.join(f'{a['ring']}.cs{a['cs']}' for a in d['attach'] if a['side']=='DOWN')})" for d in d2u if any(a['side'] == 'DOWN' for a in d['attach'])]
    n3h = sum(1 for d in devices if d["type"] == "3DIO" and d["attach"][0]["ring"] in H_RINGS)
    ha_cs = collections.defaultdict(set)
    for d in devices:
        if d["type"] == "HA":
            for a in d["attach"]:
                ha_cs[a["ring"]].add(a["cs"])
    ha_all = sorted({c for s in ha_cs.values() for c in s})
    lines = [
        (L("Summary / 汇总", "Summary"), True),
        (L(f"28 rings = 12 HRing (H0–H11) + 16 VRing (V12–V27); Topology: 全部 FullRing (闭环, 每 CS 同时有 CC+CW 邻居 ⇒ 双向), 无 HalfRing",
        f"28 rings = 12 HRing (H0–H11) + 16 VRing (V12–V27); Topology: all FullRing (closed loop, every CS has both CC and CW neighbours ⇒ bidirectional), no HalfRing"), False),
        (L(f"CS 数 [Network_parameter*.csv]: {cs_txt}; 合计 840 CS", f"CS counts [Network_parameter*.csv]: {cs_txt}; total 840 CS"), False),
        (L("RBRG 192 (每条 ConnectPoint = 1 个 H↔V 双向桥, 均 UP–UP): 每 HRing 16 个→8 个不同 VRing (每个 H-V 对 1 cc + 1 cw); 每 VRing 12 个←6 个 HRing",
        "RBRG 192 (each ConnectPoint = 1 bidirectional H↔V bridge, all UP–UP): each HRing has 16 → 8 distinct VRings (each H-V pair has 1 cc + 1 cw); each VRing has 12 ← 6 HRings"), False),
        (f"Plane A = H{hexs(sorted(r for r in planes['A'] if r in H_RINGS))} + V{hexs(sorted(r for r in planes['A'] if r in V_RINGS))}", False),
        (f"Plane B = H{hexs(sorted(r for r in planes['B'] if r in H_RINGS))} + V{hexs(sorted(r for r in planes['B'] if r in V_RINGS))}"
         + L("  (两平面之间无 RBRG; union-find = 2 个连通分量)", "  (no RBRG between the two planes; union-find = 2 connected components)"), False),
        (L(f"设备 {sum(cnt.values())}: HA {cnt['HA']} (1x2, 全在 VRing 对上, 每对 12 个, CS {ha_all[0]}..{ha_all[-1]}; 8 个用 special_routing) · "
           f"3DIO {cnt['3DIO']} (1x2: {n3h} 个在 HRing 对, {96-n3h} 个在 VRing 对) · STARS {cnt['STARS']} (0x280, V12/V13 CS4)",
           f"Devices {sum(cnt.values())}: HA {cnt['HA']} (1x2, all on VRing pairs, 12 per pair, CS {ha_all[0]}..{ha_all[-1]}; 8 use special_routing) · "
           f"3DIO {cnt['3DIO']} (1x2: {n3h} on HRing pairs, {96-n3h} on VRing pairs) · STARS {cnt['STARS']} (0x280, V12/V13 CS4)"), False),
        (L(f"D2D_SLLC {cnt['D2D_SLLC']} (1x1): 每个 VRing 的 CS0 与 CS N-1 各 1 个 · D2U_SLLC (=D2H) {cnt['D2U_SLLC']} (1x2): 位于 VRing 折返处 CS16/18 (laneA 末位 CS), "
           f"DOWN 侧 attach: {', '.join(down)}",
           f"D2D_SLLC {cnt['D2D_SLLC']} (1x1): one at CS0 and one at CS N-1 of every VRing · D2U_SLLC (=D2H) {cnt['D2U_SLLC']} (1x2): at the VRing turnaround, CS16/18 (last CS of lane A), "
           f"DOWN-side attaches: {', '.join(down)}"), False),
        (L("所有 1x2 设备都跨 Plane A/B (脚本已断言, 例外=0); D2D(1x1) 只在单一平面",
           "All 1x2 devices straddle Plane A/B (asserted by the script, exceptions = 0); D2D (1x1) sits in a single plane"), False),
        (L("数据来源分级 / Provenance", "Provenance"), True),
        (L("[真实] bottom_manyring.csv: ring 数/Hring_cnt, 192 RBRG 端点与 cc/cw, 全部设备端口与挂接 ring/CS/UP-DOWN, 平面 A/B (由 csv 计算) · "
           "port_ChangeRing_cc/cw.toml · bottom_daw.cfg: D2D→die7 映射, PG 列表, D2U→IO die14, 3DIO→顶die T1..T6",
           "[real data] bottom_manyring.csv: ring count / Hring_cnt, 192 RBRG endpoints and cc/cw, all device ports and their ring/CS/UP-DOWN attach, planes A/B (computed from the csv) · "
           "port_ChangeRing_cc/cw.toml · bottom_daw.cfg: D2D→die7 map, PG list, D2U→IO die14, 3DIO→top die T1..T6"), False),
        (L("[真实] Network_parameter0..27.csv (+_Req/_Snp 一致): CS_NUM, Topology FullRing, Link 链 CS i→i+1 含 wrap CS N-1→CS0; "
           "双向语义见 TRingConfig.cpp (FullRing 才允许首尾链路, 链路双向登记) 与 TNetwork.cpp (FullRing 每 CS 有 CC+CW 邻居)",
           "[real data] Network_parameter0..27.csv (+_Req/_Snp agree): CS_NUM, Topology FullRing, Link chain CS i→i+1 incl. wrap CS N-1→CS0; "
           "bidirectional semantics: see TRingConfig.cpp (only FullRing allows the first-to-last link, links are registered both ways) and "
           "TNetwork.cpp (FullRing: every CS has CC+CW neighbours)"), False),
        (L("[推断, 已交叉验证] 3DIO port=0x100+2·idx(+1=V侧): daw.cfg 432 条 V 侧选口全部落在本 VRing 对",
           "[inferred, cross-checked] 3DIO port=0x100+2·idx (+1 = V side): all 432 V-side port selections in daw.cfg fall on the requester's own VRing pair"), False),
        (L("[推断, 已交叉验证] 3DIO idx ↔ dv200-overall-floorplan.svg 的 48 个 io 块: H 对 / V 对 / 左右 / 上下 位置全部一致 (映射为推断: floorplan 没有 port 编号); 对照见右侧 \"3DIO 挂接对照\"",
           "[inferred, cross-checked] 3DIO idx ↔ the 48 io blocks of dv200-overall-floorplan.svg: H pair / V pair / left-right / upper-lower positions are all consistent "
           "(mapping inferred: the floorplan has no port ids); see the right-hand panel \"%s\"" % PANEL1_EN), False),
        (L("[推断/示意] 孪生环嵌套画法 (平面A 外 / 平面B 内), 跑道形折叠, 行列顺序, D2D 在闭合端 (源码 generateVringDetourRouter 用 H8–H11 \"closest to D2D\" 佐证); 非物理 floorplan",
           "[inferred/schematic] twin rings drawn nested (plane A outer / plane B inner), racetrack folding, row / column order, D2D at the closed end "
           "(supported by generateVringDetourRouter using H8–H11 \"closest to D2D\" in the source); not a physical floorplan"), False),
    ]
    y = 140
    maxw = 2640 - 40
    for s, hdr in lines:
        fs = 19 if hdr else 17
        chunks, cur = [], ""
        for ch in s:
            if tw(cur + ch, fs) > maxw and ch == " ":
                chunks.append(cur)
                cur = "      "
            else:
                cur += ch
        chunks.append(cur)
        for c in chunks:
            svg.text("header", 40, y, c, fs=fs, weight="bold" if hdr else "normal", fill="#111" if hdr else "#222")
            y += 30 if hdr else 25
    # legend box on the right half
    lx, ly = 2750, 112
    lw = W - lx - 40
    maxw = lw - 20

    def wrap(s, fs, width):
        toks_ = re.findall(r"[A-Za-z0-9_./\[\]()<>=,;:+*#@%&'\"|\\-]+|\s+|.", s)
        out, cur = [], ""
        for t in toks_:
            if tw(cur + t, fs) > width and cur.strip():
                out.append(cur.rstrip())
                cur = "" if t.isspace() else t
            else:
                cur += t
        if cur.strip():
            out.append(cur.rstrip())
        return out

    def para(s, x, yy, fs=15, fill="#111", step=21):
        for ln in wrap(s, fs, lx + lw - 20 - x):
            svg.text("header", x, yy, ln, fs=fs, fill=fill)
            yy += step
        return yy

    def row(s, x, yy, fill=None, step=21):
        """one legend text row (default fill like a bare svg.text); wraps if it does not fit. returns the number of lines."""
        lns = wrap(s, 15, lx + lw - 20 - x)
        for k_, ln in enumerate(lns):
            if fill:
                svg.text("header", x, yy + k_ * step, ln, fs=15, fill=fill)
            else:
                svg.text("header", x, yy + k_ * step, ln, fs=15)
        return len(lns)

    box_at = len(svg.layers["header"])
    svg.text("header", lx, ly + 8, L("Legend / 图例", "Legend"), fs=19, weight="bold")
    yy = ly + 38
    for k, (label, plane, typ) in enumerate((("Plane A · HRing", "A", "H"), ("Plane A · VRing", "A", "V"),
                                             ("Plane B · HRing", "B", "H"), ("Plane B · VRing", "B", "V"))):
        bx = lx + (k % 2) * 400
        svg.line("header", bx, yy - 4, bx + 54, yy - 4, PLANE_COL[(plane, typ)], LANE_SW)
        svg.text("header", bx + 66, yy, label + " (FullRing)", fs=15)
        if k % 2 == 1:
            yy += 22
    yy = para(L("外圈 = 平面A 环, 内圈 = 同 pair 的平面B 孪生环 (同 CS_NUM, CS 编号对齐); 每条线 = FullRing 双向, "
                "CW = CS 编号递增, CC = 递减; 跑道形: 一条直道 = 一个 lane, 弧 = wrap / fold",
                "Outer ring = plane A ring, inner ring = its plane B twin ring of the same pair (same CS_NUM, CS numbers aligned); every line = a bidirectional FullRing, "
                "CW = increasing CS number, CC = decreasing; racetrack: one straight = one lane, arcs = wrap / fold"), lx, yy + 2)
    yy += 4
    svg.rect("header", lx + 22, yy - 11, 2 * CS_HALF, 2 * CS_HALF, "#fff", PLANE_COL[("A", "V")], 1.6)
    svg.rect("header", lx + 40, yy - 12, 2 * CS_HALF_BIG, 2 * CS_HALF_BIG, "#fff", PLANE_COL[("A", "V")], 1.6)
    n_ = row(L("小方块 = CrossStation (CS), 全部 840 个; 挂有 RBRG / 设备的 CS 略大; 灰字 csN = 该 cell 的 H 侧 / V 侧 CS 编号 (孪生环共用)",
               "small square = CrossStation (CS), all 840; CS carrying an RBRG / device are slightly larger; grey csN = H-side / V-side CS index of the cell (shared by the twin rings)"),
             lx + 66, yy)
    yy += 30 + (n_ - 1) * 21
    # RBRG glyph:  CS --- [cc] --- CS
    gx, gy = lx + 4, yy - 5
    svg.rect("header", gx, gy - CS_HALF_BIG, 2 * CS_HALF_BIG, 2 * CS_HALF_BIG, "#fff", PLANE_COL[("A", "H")], 1.6)
    svg.line("header", gx + 2 * CS_HALF_BIG, gy, gx + 24, gy, "#555", 1.4)
    svg.add("header", f'<rect x="{f1(gx + 24)}" y="{f1(gy - RBRG_HT / 2)}" width="{f1(RBRG_W)}" height="{f1(RBRG_HT)}" rx="3" fill="#111" stroke="#111" stroke-width="1.3"/>'
                      f'<text x="{f1(gx + 24 + RBRG_W / 2)}" y="{f1(gy + 3.6)}" font-size="10" font-weight="bold" text-anchor="middle" fill="#fff">cc</text>')
    svg.line("header", gx + 24 + RBRG_W, gy, gx + 48 + RBRG_W, gy, "#555", 1.4)
    svg.rect("header", gx + 48 + RBRG_W, gy - CS_HALF_BIG, 2 * CS_HALF_BIG, 2 * CS_HALF_BIG, "#fff", PLANE_COL[("A", "V")], 1.6)
    gx2 = gx + 72 + RBRG_W + 2 * CS_HALF_BIG
    svg.add("header", f'<rect x="{f1(gx2)}" y="{f1(gy - RBRG_HT / 2)}" width="{f1(RBRG_W)}" height="{f1(RBRG_HT)}" rx="3" fill="#fff" stroke="#111" stroke-width="1.3"/>'
                      f'<text x="{f1(gx2 + RBRG_W / 2)}" y="{f1(gy + 3.6)}" font-size="10" font-weight="bold" text-anchor="middle" fill="#111">cw</text>')
    n_ = row(L("■—[cc]—■ / [cw]: H环 CS — bridge — V环 CS (两端均为 UP 口); 黑底 = cc, 白底 = cw",
               "■—[cc]—■ / [cw]: H-ring CS — bridge — V-ring CS (both ends are UP ports); black = cc, white = cw"), gx2 + RBRG_W + 14, yy)
    yy += 24 + (n_ - 1) * 21
    yy = para(L("cc/cw: 结构相同, 只差 [dat] l1SwapDirection (cc=0, cw=1); 每对 H-V 环恰好 1 cc + 1 cw; L1 swap 机制 (出口缓冲 slot < 6 进入, > 8 退出; "
                "swap 期间 Dat 只与 CC 流 (cc) / CW 流 (cw) swap) 详见右侧 \"RBRG-cc vs RBRG-cw\" 示意图",
                "cc/cw: same structure, differ only in [dat] l1SwapDirection (cc=0, cw=1); every H-V ring pair has exactly 1 cc + 1 cw; L1 swap mechanism "
                "(enter when output-buffer slots < 6, exit when > 8; during swap Dat swaps only with the CC stream (cc) / CW stream (cw)) — see the right-hand panel \"RBRG-cc vs RBRG-cw\""),
              lx, yy, fs=15, fill="#222")
    yy = para(L("3DIO 标签 3D#i = 3DIO 节点 idx (0..47): 同一 idx 的 H 口 0x100+2i 与 V 口 0x101+2i 都标 3D#i; H/V 配对与 floorplan 位置见右侧 \"3DIO 挂接对照\"; "
                "UP / DOWN 含义见右侧 \"UP 挂载 vs DOWN 挂载\"",
                "3DIO label 3D#i = 3DIO node idx (0..47): the H port 0x100+2i and V port 0x101+2i of one idx are both labelled 3D#i; H/V pairing and floorplan position: "
                "see the right-hand panel \"%s\"; meaning of UP / DOWN: see the panel \"UP mount vs DOWN mount\"" % PANEL1_EN),
              lx, yy, fs=15, fill="#222")
    yy += 6
    names = (("HA", "HA (circle)"), ("3DIO", L("3DIO (diamond) +顶die T1..T6", "3DIO (diamond) + top die T1..T6")),
             ("D2D_SLLC", L("D2D_SLLC (triangle) →die7 sllc / PG(灰)", "D2D_SLLC (triangle) →die7 sllc / PG (grey)")),
             ("D2U_SLLC", "D2U_SLLC = D2H (hexagon) →IO die14"), ("STARS", "STARS (star)"))
    names_k = list(enumerate(names))
    for k, (typ, name) in names_k:
        bx = lx + (k % 2) * 560
        svg.add("header", shape_marker(typ, bx + 22, yy - 5))
        svg.text("header", bx + 50, yy, name, fs=15)
        if k % 2 == 1 or k == len(names) - 1:
            yy += 26
    n_ = row(L("D2D 标签 sNN = 对端 die7 sllc NN (0xNN PG = 本 die PG 口, 无对端); 灰色三角 = PG",
               "D2D label sNN = peer die7 sllc NN (0xNN PG = PG port of this die, no peer); grey triangle = PG"), lx, yy)
    yy += 26 + (n_ - 1) * 21
    svg.line("header", lx, yy - 5, lx + 54, yy - 5, "#444", 1.7)
    svg.line("header", lx + 460, yy - 5, lx + 514, yy - 5, "#444", 1.7)
    svg.add("header", f'<line x1="{f1(lx + 460)}" y1="{f1(yy - 5)}" x2="{f1(lx + 514)}" y2="{f1(yy - 5)}" stroke="#fff" stroke-width="3" stroke-dasharray="4 3"/>')
    svg.text("header", lx + 66, yy, L("实线 stub = UP 挂载", "solid stub = UP mount"), fs=15)
    svg.text("header", lx + 526, yy, L("虚线 stub = DOWN 挂载 (标签 cs 后带 D)", "dashed stub = DOWN mount (a D follows the cs in the label)"), fs=15)
    yy += 24
    yy = para(L("1x2 设备 = 1 个节点 + 2 条 stub (孪生环设备: 节点在双环之间; 跨两个 V pair 的 D2U: 节点在 V 环下方一行); "
                "1x1 的 D2D: 外圈环的节点在环外, 内圈环的节点在内圈之内; 标签 port@CS",
                "1x2 device = 1 node + 2 stubs (twin-ring devices: node between the two rings; D2U spanning two V pairs: node in the row below the V rings); "
                "1x1 D2D: the outer-ring node sits outside the ring, the inner-ring node inside the inner ring; label port@CS"), lx, yy, fs=15)
    n_ = row(L("HalfRing (单向): 开链, 两端 U-turn 折叠, 一周期延迟=2*chain+2 — 底die 28 环中 0 个 (Network_parameter*.csv)",
               "HalfRing (unidirectional): open chain, both ends U-turn folded, one-round latency = 2*chain+2 — 0 of the 28 Bottom-die rings (Network_parameter*.csv)"),
             lx, yy, fill="#a00")
    yy += 22 + (n_ - 1) * 21
    n_ = row(L("H 行(上→下): H10/11, H8/9, H6/7, H4/5, H2/3, H0/1;  V 列(左→右): V12/13 … V26/27;  CS0 端在顶/左端",
               "H rows (top→bottom): H10/11, H8/9, H6/7, H4/5, H2/3, H0/1;  V columns (left→right): V12/13 … V26/27;  CS0 end at the top / left"), lx, yy)
    yy += 14 + (n_ - 1) * 21
    svg.layers["header"].insert(box_at, f'<rect x="{f1(lx - 14)}" y="{f1(ly - 18)}" width="{f1(lw + 14)}" height="{f1(yy - (ly - 18))}" fill="#ffffff" stroke="#9aa5b1" stroke-width="1.2"/>')
    check(yy < HEADER_H - 50, f"legend too tall: ends at y={yy}")


# ----------------------------------------------------------------------------
# Figure 2
# ----------------------------------------------------------------------------
CELL_FILL = {"HA": "#bfe8c8", "3DIO": "#e1cdf0", "D2D_SLLC": "#f8c4d6", "D2U_SLLC": "#e8d2b0", "STARS": "#ffe680"}
RBRG_CELL = {"cc": ("#4a4a4a", "#ffffff"), "cw": ("#c9c9c9", "#000000")}


def fig2(rbrg, devices, facts, pg, links, tdio):
    plane_of = facts["plane_of"]
    # cell contents
    cells = collections.defaultdict(list)    # (ring,cs) -> list of (label, fill, textcolor)
    for b in rbrg:
        cells[(b["h_ring"], b["h_cs"])].append((f"V{b['v_ring']} {b['cfg']}", *RBRG_CELL[b["cfg"]]))
        cells[(b["v_ring"], b["v_cs"])].append((f"H{b['h_ring']} {b['cfg']}", *RBRG_CELL[b["cfg"]]))
    for d in devices:
        for a in d["attach"]:
            lab = d["port"] + (" D" if a["side"] == "DOWN" else "")
            cells[(a["ring"], a["cs"])].append((lab, CELL_FILL[d["type"]], "#000000"))
    max_n = max(len(v) for v in cells.values())
    COLW, HDRW, LH = 98, 440, 14
    ROWH = max(32, LH * max_n + 8)
    NCOL = 38
    W = HDRW + NCOL * COLW + 80
    x0, y0 = 40, 190
    # layout of the lower tables
    mat_y = y0 + 40 + 28 * ROWH + 110
    MAT_HDR = 120
    MCW = (W - 80 - MAT_HDR) / 16
    MRH = 44
    d2d_y = mat_y + 60 + 12 * MRH + 120
    d2d_rows = 8
    d2u_y = d2d_y + 40 + d2d_rows * 26 + 70
    H = int(d2u_y + 40 + 10 * 26 + 80)
    svg = Svg(W, H)
    svg.rect("bg", 0, 0, W, H, "#ffffff")
    svg.text("t", 40, 56, "底die (Bottom die 0) 挂载表 — 来源 docs/bottom_manyring.csv (ConnectPoint / ConnectDev)", fs=36, weight="bold")
    svg.text("t", 40, 90, "Figure 2 · 每个 (ring, CS) 上的全部挂载; RBRG 写对端环 + cc/cw; 设备写 port (D = DOWN 侧); 灰格 = 超出该环 CS_NUM  ·  "
             "挂载/对端 = csv/daw.cfg 真实数据; CS_NUM / FullRing = Network_parameter*.csv 真实数据", fs=17, fill="#444")
    # legend
    lx, ly = 40, 112
    items = [("RBRG cc", RBRG_CELL["cc"][0], "#fff"), ("RBRG cw", RBRG_CELL["cw"][0], "#000")] + \
            [(t, CELL_FILL[t], "#000") for t in DEV_TYPES]
    for name, fill, tc in items:
        svg.rect("t", lx, ly, 150, 26, fill, "#666", 0.8)
        svg.text("t", lx + 75, ly + 18, name, fs=14, anchor="middle", fill=tc)
        lx += 162
    svg.rect("t", lx, ly, 150, 26, "#d4d4d4", "#666", 0.8)
    svg.text("t", lx + 75, ly + 18, "超出 CS_NUM", fs=14, anchor="middle")
    lx += 162
    svg.text("t", lx, ly + 18, "格内多项 = 同一 (ring,CS) 上有多个挂载 (如 UP+DOWN)", fs=14, fill="#444")
    # header row
    svg.text("t", x0, y0 + 24, "Ring | 类型 | CS_NUM | Topology | Plane | #RBRG", fs=14, weight="bold")
    for c in range(NCOL):
        svg.rect("t", x0 + HDRW + c * COLW, y0, COLW, 34, "#e8ecf2", "#999", 0.8)
        svg.text("t", x0 + HDRW + c * COLW + COLW / 2, y0 + 23, f"CS{c}", fs=14, anchor="middle", weight="bold")
    per_ring = collections.Counter()
    for b in rbrg:
        per_ring[b["h_ring"]] += 1
        per_ring[b["v_ring"]] += 1
    y = y0 + 40
    for ring in range(28):
        typ = "H" if ring in H_RINGS else "V"
        pcol = PLANE_COL[(plane_of[ring], typ)]
        svg.rect("t", x0, y, HDRW - 6, ROWH, "#ffffff", pcol, 1.6)
        svg.rect("t", x0, y, 8, ROWH, pcol, "none")
        svg.text("t", x0 + 18, y + ROWH / 2 + 5,
                 f"{typ}{ring}  ·  {CSN[ring]}CS  ·  FullRing 双向  ·  平面{plane_of[ring]}  ·  RBRG {per_ring[ring]}",
                 fs=15, weight="bold", fill=pcol)
        for c in range(NCOL):
            cx = x0 + HDRW + c * COLW
            items = cells.get((ring, c), [])
            if c >= CSN[ring]:
                check(not items, f"attachment beyond CS_NUM at ring {ring} cs {c}")
                svg.rect("t", cx, y, COLW, ROWH, "#d4d4d4", "#bdbdbd", 0.6)
                continue
            svg.rect("t", cx, y, COLW, ROWH, "#ffffff", "#bdbdbd", 0.6)
            if items:
                sub = (ROWH - 2) / len(items)
                for i, (lab, fill, tc) in enumerate(items):
                    svg.rect("t", cx + 1, y + 1 + i * sub, COLW - 2, sub, fill, "#ffffff", 0.6)
                    svg.text("t", cx + COLW / 2, y + 1 + i * sub + sub / 2 + 4.5, lab, fs=12.5, anchor="middle", fill=tc)
        y += ROWH
    # ---- RBRG matrix
    svg.text("t", 40, mat_y - 12, "RBRG 连接矩阵 (12 HRing × 16 VRing): 每格两行 'cc hCS↔vCS' / 'cw hCS↔vCS'; 色 = 所属平面", fs=24, weight="bold")
    mx0, my0 = 40, mat_y + 10
    svg.rect("t", mx0, my0, MAT_HDR, 40, "#e8ecf2", "#999", 0.8)
    for j, v in enumerate(V_RINGS):
        svg.rect("t", mx0 + MAT_HDR + j * MCW, my0, MCW, 40, "#e8ecf2", "#999", 0.8)
        svg.text("t", mx0 + MAT_HDR + j * MCW + MCW / 2, my0 + 17, f"V{v}", fs=15, anchor="middle", weight="bold", fill=PLANE_COL[(plane_of[v], "V")])
        svg.text("t", mx0 + MAT_HDR + j * MCW + MCW / 2, my0 + 34, f"{CSN[v]}CS · 平面{plane_of[v]}", fs=12, anchor="middle", fill="#444")
    pair = collections.defaultdict(dict)
    for b in rbrg:
        pair[(b["h_ring"], b["v_ring"])][b["cfg"]] = (b["h_cs"], b["v_cs"])
    pale = {"A": "#e3eefb", "B": "#fdebd3"}
    for i, h in enumerate(H_RINGS):
        yy = my0 + 40 + i * MRH
        svg.rect("t", mx0, yy, MAT_HDR, MRH, "#e8ecf2", "#999", 0.8)
        svg.text("t", mx0 + MAT_HDR / 2, yy + 19, f"H{h}", fs=15, anchor="middle", weight="bold", fill=PLANE_COL[(plane_of[h], "H")])
        svg.text("t", mx0 + MAT_HDR / 2, yy + 36, f"{CSN[h]}CS · 平面{plane_of[h]}", fs=12, anchor="middle", fill="#444")
        for j, v in enumerate(V_RINGS):
            cx = mx0 + MAT_HDR + j * MCW
            p = pair.get((h, v))
            if not p:
                svg.rect("t", cx, yy, MCW, MRH, "#e4e4e4", "#bbb", 0.6)
                continue
            svg.rect("t", cx, yy, MCW, MRH, pale[plane_of[h]], "#9aa5b1", 0.8)
            for k, cfg in enumerate(("cc", "cw")):
                hc, vc = p[cfg]
                svg.text("t", cx + MCW / 2, yy + 18 + k * 17, f"{cfg} {hc}↔{vc}", fs=14, anchor="middle")
    # ---- D2D table
    svg.text("t", 40, d2d_y - 14, "D2D_SLLC (32 × 1x1, bottom die 0 ↔ bottom die 7; 来源 bottom_daw.cfg sllc_link_connect 0 src 7 tgt)  PG = sllc_d2d_pg_list 0 "
             + " ".join(map(str, pg[0])) + " (无 link 行)", fs=22, weight="bold")
    d2d = [d for d in devices if d["type"] == "D2D_SLLC"]
    colw = (W - 80) / 4
    sub = [("port", 90), ("ring", 90), ("cs", 70), ("→ die7 sllc / PG", colw - 250 - 20)]
    for blk in range(4):
        bx = 40 + blk * colw
        cx = bx
        for name, w in sub:
            svg.rect("t", cx, d2d_y, w, 26, "#e8ecf2", "#999", 0.8)
            svg.text("t", cx + w / 2, d2d_y + 18, name, fs=14, anchor="middle", weight="bold")
            cx += w
        for r in range(d2d_rows):
            d = d2d[blk * d2d_rows + r]
            p = int(d["port"], 16)
            a = d["attach"][0]
            tgt = "PG" if p in pg[0] else f"die7 sllc {links[p]} (0x{links[p]:02x})"
            vals = [d["port"], f"V{a['ring']}", str(a["cs"]) + (" (N-1)" if a["cs"] == CSN[a["ring"]] - 1 else " (CS0)" if a["cs"] == 0 else ""), tgt]
            cx = bx
            for (name, w), val in zip(sub, vals):
                fill = "#fdd5e2" if val == "PG" else "#ffffff"
                svg.rect("t", cx, d2d_y + 26 + r * 26, w, 26, fill, "#bbb", 0.6)
                svg.text("t", cx + w / 2, d2d_y + 26 + r * 26 + 18, val, fs=14, anchor="middle", weight="bold" if val == "PG" else "normal")
                cx += w
    # ---- D2U table
    svg.text("t", 40, d2u_y - 14, "D2U_SLLC = D2H (10 × 1x2, bottom die 0 ↔ IO die 14; 来源 bottom_daw.cfg sllc_link_connect 0 32..41 14 32..41)", fs=22, weight="bold")
    cols = [("port", 110), ("attach 1 (ring cs side)", 330), ("attach 2 (ring cs side)", 330), ("DOWN 侧?", 210), ("→", 260)]
    cx = 40
    for name, w in cols:
        svg.rect("t", cx, d2u_y, w, 26, "#e8ecf2", "#999", 0.8)
        svg.text("t", cx + w / 2, d2u_y + 18, name, fs=14, anchor="middle", weight="bold")
        cx += w
    d2u = [d for d in devices if d["type"] == "D2U_SLLC"]
    for r, d in enumerate(d2u):
        a1, a2 = d["attach"]
        dn = [f"V{a['ring']} cs{a['cs']}" for a in d["attach"] if a["side"] == "DOWN"]
        vals = [d["port"], f"V{a1['ring']} cs{a1['cs']} {a1['side']}", f"V{a2['ring']} cs{a2['cs']} {a2['side']}",
                ", ".join(dn) if dn else "—", "IO die 14"]
        cx = 40
        for (name, w), val in zip(cols, vals):
            svg.rect("t", cx, d2u_y + 26 + r * 26, w, 26, "#fff4e6" if dn and name.startswith("DOWN") else "#ffffff", "#bbb", 0.6)
            svg.text("t", cx + w / 2, d2u_y + 26 + r * 26 + 18, val, fs=14, anchor="middle")
            cx += w
    return svg.render(["bg", "t"]), (W, H)


# ----------------------------------------------------------------------------
# main
# ----------------------------------------------------------------------------
def build_json(rbrg, devices, facts, drawn, pg, links, tdio):
    plane_of = facts["plane_of"]
    hv = collections.defaultdict(set)
    cnt = collections.Counter()
    for b in rbrg:
        hv[b["h_ring"]].add(b["v_ring"])
        hv[b["v_ring"]].add(b["h_ring"])
        cnt[b["h_ring"]] += 1
        cnt[b["v_ring"]] += 1
    rings = [dict(id=r, type="H" if r in H_RINGS else "V", cs_num=CSN[r], topology=TOPO[r], bidirectional=TOPO[r] == "FullRing",
                  cs_num_source=f"docs/Network_parameter{r}.csv (+_Req/_Snp)",
                  topology_source=f"docs/Network_parameter{r}.csv: Topology + closed Link chain CS {CSN[r] - 1} -> CS 0",
                  plane=plane_of[r], rbrg_count=cnt[r], connected_rings=sorted(hv[r])) for r in range(28)]
    rb = [dict(h_ring=b["h_ring"], h_cs=b["h_cs"], v_ring=b["v_ring"], v_cs=b["v_cs"], cfg=b["cfg"]) for b in rbrg]
    devs = []
    for d in devices:
        p = int(d["port"], 16)
        if d["type"] == "3DIO":
            idx = (p - 0x100) // 2
            note = f"idx {idx} -> top die T{tdio[idx][0]}"
        elif d["type"] == "D2D_SLLC":
            note = "PG" if p in pg[0] else f"-> die7 sllc {links[p]}"
        elif d["type"] == "D2U_SLLC":
            note = "D2H; -> IO die 14"
        elif d["type"] == "HA" and d["toml"] == "port_ha_special_routing.toml":
            note = "port_ha_special_routing.toml"
        else:
            note = ""
        devs.append(dict(type=d["type"], port=d["port"], attach=d["attach"], note=note))
    provenance = {
        "real": ["docs/bottom_manyring.csv: ring count, Hring_cnt, ConnectPoint (RBRG ends, cc/cw), ConnectDev (ports, ring/CS/side)",
                 "docs/port_ChangeRing_cc.toml / port_ChangeRing_cw.toml",
                 "docs/bottom_daw.cfg: D2D -> die7 link map, PG list, D2U -> IO die 14, 3DIO -> top die",
                 "planes A/B: computed from csv ConnectPoint",
                 "docs/Network_parameter0..27.csv (+_Req/_Snp, all three agree): CS_NUM, Node_list, Topology FullRing, "
                 "Link chain CS i -> i+1 incl. wrap CS N-1 -> CS0",
                 "FullRing = bidirectional: src/TRingConfig.cpp (wrap link only legal for FullRing, links stored both ways), "
                 "src/TNetwork.cpp (FullRing: every CS has CC and CW neighbours)"],
        "cross_checked": ["3DIO port = 0x100+2*idx (+1 = V side), inferred: all 432 V-side selections in daw.cfg lie on the requester's VRing pair",
                          "noc_setup.md 4.2 CS counts match Network_parameter*.csv on all 28 rings",
                          "3DIO idx <-> dv200-overall-floorplan.svg 48 io-blocks: H pair/V pair/left-right/upper-lower all consistent "
                          "(mapping inferred: floorplan has no port ids)"],
        "not_evidence": ["out/*/config/parameter_AI_bottom/ring_cfg/Network_parameter*.csv: written by tests/soc_sim/gen_config.py "
                         "with 'Topology FullRing' hard-coded and inferred link latencies"],
        "inferred_schematic": ["twin-ring nesting (plane A outer / plane B inner), racetrack folding and lane split",
                               "H row / V column order",
                               "D2D at closed end (supported by generateVringDetourRouter using H8-H11 'closest to the D2D_SLLC')",
                               "not a physical floorplan"],
        "md_errors_found": ["topology.md: 3DIO 48 ports / 0x130-0x15f empty (csv: 96 ports, all mounted)",
                            "topology.md: every ring 25 CS (Network_parameter*.csv: 24/25/33/37/38)",
                            "topology.md: D2U = Die-to-Upper top die (daw.cfg: IO die 14)",
                            "noc_setup.md: 3DIO count 64 (csv: 96)"],
    }
    return {"rings": rings, "rbrg": rb, "devices": devs, "planes": facts["planes"], "drawn_counts": drawn,
            "three_dio_nodes": three_dio_nodes(devices, tdio),
            "provenance": provenance}


def png(svg_path):
    out = svg_path.with_suffix(".png")
    subprocess.run(["rsvg-convert", "-o", str(out), str(svg_path)], check=True)
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description="Generate the bottom-die topology figures.")
    ap.add_argument("--lang", choices=("zh", "en"), default="zh",
                    help="zh (default): write Figure 1 + Figure 2 + facts JSON; en: write only bottom_die_noc_topology_en.svg/.png")
    args = ap.parse_args(argv)
    set_lang(args.lang)
    rbrg, devices = parse_manyring()
    pg, links, io_links, tdio = parse_daw()
    facts, log = analyse(rbrg, devices, pg, links, io_links, tdio)
    lay = Layout(rbrg, devices, facts["plane_of"])
    log.append(f"layout: twin pairs as concentric racetracks (plane A outer, plane B inner): I={I_GAP:g} T={T_GAP:g} R_out={RO:g} R_in={HI:g}, "
               f"pitch X={PX:g} Y={PY:g}; 28 FullRing = 56 lanes + 56 arcs; {lay.n_anchor} anchors (192 RBRG x 2 ends) strictly monotone on every lane, "
               f"twin anchors identical; 96 crossing cells x 2 RBRG (48 blocks x 2 cells); every CS on its lane straight, CS pitch >= 40")
    svg1, drawn, placer, stats = fig1(rbrg, devices, facts, lay, pg, links, tdio)
    log.append(f"fig1 checks: no overlap among CS squares / bridge boxes / device nodes ({stats['overlap_pairs_checked']} neighbour pairs tested); "
               f"no node/bridge touches a lane; RBRG/HA/3DIO/STARS/D2D stubs cross 0 lanes; D2U cross-pair stubs ({stats['d2u_cross_pair_devices']} devices) cross <= {stats['max_d2u_stub_lane_crossings']} lanes "
               f"(total {stats['d2u_cross_total']}); stubs touch no other CS/node/bridge/ring label")
    log.append(f"label checks: {stats['cs_labels']} cell CS-index labels each nearer to its own twin CS squares than to any other CS square (box/anchor/centre), "
               f"max box distance {stats['cs_label_max_dist']:.1f}px (<= {CSL_MAX:g}), leaders {stats['cs_label_leaders']}; "
               f"{stats['dev_labels']} device labels: nearest node is own or leader (leaders {stats['dev_label_leaders']}); "
               f"D2U cross-pair rules: outer CS = 24px out + straight down (0 crossings), inner CS = 20px in + straight down (2 crossings), "
               f"{stats['d2u_levels']} row levels, >= {D2U_CLEAR:g}px from other CS/node/bridge/label, no parallel stubs < {PAR_CLEAR:g}px")
    log.append("3DIO: 48 nodes (idx = (port-0x100)//2, H port even / V port odd) fill all 48 dv200-overall-floorplan.svg slots (band, col, u) exactly once; "
               "top die T == 3-band (col<4) / 6-band (col>=4), top io = idx%8; in the main figure every H port lies just left (col<4) / right (col>=4) of its V pair "
               "bundle and every V port lies between the two H rows of its band")
    log.append("right column panels (x,y,w,h): " + "; ".join(f"{n} = ({b[0]:.0f},{b[1]:.0f},{b[2]:.0f},{b[3]:.0f})" for n, b in stats["panels"])
               + "; no text/block overlaps, everything inside the column, column starts right of the main figure")
    if LANG == "en":
        (HERE / "bottom_die_noc_topology_en.svg").write_text(svg1, encoding="utf-8")
        p1, p2, size2 = png(HERE / "bottom_die_noc_topology_en.svg"), "(not written in --lang en)", ("-", "-")
    else:
        (HERE / "bottom_die_noc_topology.svg").write_text(svg1, encoding="utf-8")
        svg2, size2 = fig2(rbrg, devices, facts, pg, links, tdio)
        (HERE / "bottom_die_mount_map.svg").write_text(svg2, encoding="utf-8")
        js = build_json(rbrg, devices, facts, drawn, pg, links, tdio)
        (HERE / "bottom_die_topology_facts.json").write_text(json.dumps(js, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        p1, p2 = png(HERE / "bottom_die_noc_topology.svg"), png(HERE / "bottom_die_mount_map.svg")
    print("== asserted facts ==")
    for l in log:
        print(" -", l)
    print(f" - drawn_counts (counted in Figure 1 SVG): {drawn}")
    print(f" - fig1 canvas {stats['canvas'][0]}x{stats['canvas'][1]} (main figure {lay.W}x{lay.H} + right column x={lay.W + COL_GAP:.0f}..{lay.W + COL_GAP + COL_W:.0f}); fig2 size {size2[0]}x{size2[1]}")
    print(f" - label placement: displaced={placer.displaced}, crowded(unresolved)={len(placer.crowded)} {placer.crowded[:10]}")
    print("outputs:", p1, p2)


if __name__ == "__main__":
    main()
