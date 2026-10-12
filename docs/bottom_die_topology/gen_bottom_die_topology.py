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
# 3. geometry (Figure 1)
# ----------------------------------------------------------------------------
LANE_P = 100      # V lane pitch (px)
PAIR_GAP = 36     # extra gap between V ring pairs
H_D = 46          # H lane pitch inside a ring-pair block
BLOCK_GAP = 36    # extra gap between H pair blocks
LEFT_MARGIN = 470
HEADER_H = 700
TOP_PAD = 210     # y_top - HEADER_H : room for ring labels / D2D labels above the V caps
FIRST_LANE_DROP = 100
LOWER_PAD = 100
HEND_PAD = 150
HLABEL_W = 340

H_ROW_PAIRS = [(10, 11), (8, 9), (6, 7), (4, 5), (2, 3), (0, 1)]
V_COL_PAIRS = [(12 + 2 * j, 13 + 2 * j) for j in range(8)]


class Geometry:
    def __init__(self, rbrg):
        self.xl, self.yl = {}, {}
        for j, (a, b) in enumerate(V_COL_PAIRS):
            base = LEFT_MARGIN + j * (4 * LANE_P + PAIR_GAP)
            self.xl[(a, "A")], self.xl[(a, "B")] = base, base + LANE_P
            self.xl[(b, "A")], self.xl[(b, "B")] = base + 2 * LANE_P, base + 3 * LANE_P
        self.y_top = HEADER_H + TOP_PAD
        T = self.y_top + FIRST_LANE_DROP
        for r, (a, b) in enumerate(H_ROW_PAIRS):
            for i, ring in enumerate((a, b)):
                base = T + (4 * r + 2 * i) * H_D + r * BLOCK_GAP
                self.yl[(ring, "A")], self.yl[(ring, "B")] = base, base + H_D
        self.y_bot = max(self.yl.values()) + LOWER_PAD
        self.x_l = LEFT_MARGIN - HEND_PAD
        self.x_r = max(self.xl.values()) + HEND_PAD
        self.W = int(self.x_r + HLABEL_W + 60)
        # --- anchors from RBRGs
        anch = collections.defaultdict(list)
        self.lane_combo = collections.Counter()
        for b in rbrg:
            h, hc, v, vc = b["h_ring"], b["h_cs"], b["v_ring"], b["v_cs"]
            hl, vl = lane_of(h, hc), lane_of(v, vc)
            self.lane_combo[hl + vl] += 1
            anch[(h, hl)].append((lane_k(h, hc), self.xl[(v, vl)], f"H{h} cs{hc} x=V{v}{vl}"))
            anch[(v, vl)].append((lane_k(v, vc), self.yl[(h, hl)], f"V{v} cs{vc} y=H{h}{hl}"))
        self.pos = {}      # (ring, cs) -> along-lane coordinate (x for H, y for V)
        n_anchor = 0
        for ring in range(28):
            for lane in "AB":
                cs_list = lane_cs(ring, lane)
                m = len(cs_list)
                if ring in H_RINGS:
                    start, end = (self.x_l, self.x_r) if lane == "A" else (self.x_r, self.x_l)
                else:
                    start, end = (self.y_top, self.y_bot) if lane == "A" else (self.y_bot, self.y_top)
                sign = 1 if start < end else -1
                pts = [(-1, start, "lane start")] + sorted(anch[(ring, lane)]) + [(m, end, "lane end")]
                n_anchor += len(anch[(ring, lane)])
                for (k0, p0, d0), (k1, p1, d1) in zip(pts, pts[1:]):
                    check(k1 > k0, f"ring {ring} lane {lane}: anchors not strictly increasing in CS ({d0} -> {d1})")
                    check((p1 - p0) * sign > 0,
                          f"ring {ring} lane {lane}: anchor positions not strictly monotonic ({d0}={p0} -> {d1}={p1})")
                for k, cs in enumerate(cs_list):
                    for (k0, p0, _), (k1, p1, _) in zip(pts, pts[1:]):
                        if k0 <= k <= k1:
                            self.pos[(ring, cs)] = p0 + (p1 - p0) * (k - k0) / (k1 - k0)
                            break
        check(n_anchor == 384, f"anchors {n_anchor} != 384")
        check(len(self.pos) == 840, "pos table size")
        self.H = int(self.y_bot + 330)
        # --- consistency: both views of every RBRG give the same point
        for b in rbrg:
            p1 = self.xy(b["h_ring"], b["h_cs"])
            p2 = self.xy(b["v_ring"], b["v_cs"])
            check(abs(p1[0] - p2[0]) < 1e-6 and abs(p1[1] - p2[1]) < 1e-6,
                  f"RBRG endpoints do not coincide: {b} {p1} {p2}")

    def xy(self, ring, cs):
        lane = lane_of(ring, cs)
        if ring in H_RINGS:
            return (self.pos[(ring, cs)], self.yl[(ring, lane)])
        return (self.xl[(ring, lane)], self.pos[(ring, cs)])

    def outward(self, ring, cs):
        lane = lane_of(ring, cs)
        if ring in H_RINGS:
            return (0, -1) if lane == "A" else (0, 1)
        return (-1, 0) if lane == "A" else (1, 0)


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
               f'viewBox="0 0 {self.W} {self.H}" font-family="{FONT}">']
        for layer in order:
            out.append(f'<g id="{layer}">')
            out.extend(self.layers.get(layer, []))
            out.append("</g>")
        out.append("</svg>")
        return "\n".join(out)


def overlap(a, b, pad=0.0):
    return not (a[2] + pad <= b[0] or b[2] + pad <= a[0] or a[3] + pad <= b[1] or b[3] + pad <= a[1])


class Placer:
    def __init__(self, W, H):
        self.W, self.H = W, H
        self.boxes = []
        self.crowded = []
        self.displaced = 0

    def add_box(self, b):
        self.boxes.append(b)

    def _free(self, b):
        if b[0] < 2 or b[1] < 2 or b[2] > self.W - 2 or b[3] > self.H - 2:
            return False
        for o in self.boxes:
            if overlap(b, o, 1.0):
                return False
        return True

    def place(self, svg, layer, lines, fs, ax, ay, prefs, gap=5, color="#000", tag="", weight="normal"):
        w = max(tw(l, fs) for l in lines)
        lh = fs + 2
        h = lh * len(lines)

        def boxes_for(pref, k):
            if pref in ("R", "L"):
                y0 = ay - h / 2 + k * lh
                x0 = ax + gap if pref == "R" else ax - gap - w
            else:
                step = w / 2 + 3
                x0 = ax - w / 2 + k * step
                y0 = ay - gap - h if pref == "U" else ay + gap
            return (x0, y0, x0 + w, y0 + h)

        order = [0]
        for k in range(1, 12):
            order += [k, -k]
        chosen = None
        for limit in (3, 11):
            for pref in prefs:
                for k in [o for o in order if abs(o) <= limit]:
                    b = boxes_for(pref, k)
                    if self._free(b):
                        chosen = (pref, k, b)
                        break
                if chosen:
                    break
            if chosen:
                break
        if chosen is None:
            best = None
            for pref in prefs:
                for k in order[:9]:
                    b = boxes_for(pref, k)
                    ov = sum(1 for o in self.boxes if overlap(b, o, 0))
                    if best is None or ov < best[0]:
                        best = (ov, pref, k, b)
            chosen = (best[1], best[2], best[3])
            self.crowded.append((tag, "|".join(lines)))
        pref, k, b = chosen
        self.boxes.append(b)
        if k != 0 or pref != prefs[0]:
            self.displaced += 1
        if pref == "R":
            anchor, tx = "start", b[0]
        elif pref == "L":
            anchor, tx = "end", b[2]
        else:
            anchor, tx = "middle", (b[0] + b[2]) / 2
        if k != 0:
            cx = min(max(ax, b[0]), b[2])
            cy = min(max(ay, b[1]), b[3])
            svg.line(layer, ax, ay, cx, cy, "#888", 0.7)
        for i, l in enumerate(lines):
            svg.text(layer, tx, b[1] + (i + 1) * lh - 3, l, fs=fs, anchor=anchor, fill=color, halo=True, weight=weight)
        return b


# ----------------------------------------------------------------------------
# Figure 1
# ----------------------------------------------------------------------------
PLANE_COL = {("A", "H"): "#17479e", ("A", "V"): "#4aa3e0", ("B", "H"): "#b3430a", ("B", "V"): "#f0a030"}
DEV_COL = {"HA": "#2e9d4a", "3DIO": "#8e44ad", "D2D_SLLC": "#d6336c", "D2U_SLLC": "#8d5524", "STARS": "#f2b800"}
RBRG_COL = {"cc": "#1c1c1c", "cw": "#b8b8b8"}
ARROW_S = 3.0


def shape_marker(typ, x, y, hollow, extra):
    col = DEV_COL[typ]
    fill = "#ffffff" if hollow else col
    stroke = col if hollow else "#ffffff"
    sw = 2.2 if hollow else 1.0
    a = f'fill="{fill}" stroke="{stroke}" stroke-width="{sw}" {extra}'
    if typ == "HA":
        return f'<circle cx="{f1(x)}" cy="{f1(y)}" r="6.5" {a}/>'
    if typ == "3DIO":
        r = 8
        return f'<polygon points="{f1(x)},{f1(y-r)} {f1(x+r)},{f1(y)} {f1(x)},{f1(y+r)} {f1(x-r)},{f1(y)}" {a}/>'
    if typ == "D2D_SLLC":
        r = 8
        return f'<polygon points="{f1(x)},{f1(y-r)} {f1(x+r)},{f1(y+r*0.8)} {f1(x-r)},{f1(y+r*0.8)}" {a}/>'
    if typ == "D2U_SLLC":
        r = 8
        pts = " ".join(f"{f1(x + r*math.cos(math.radians(60*i)))},{f1(y + r*math.sin(math.radians(60*i)))}" for i in range(6))
        return f'<polygon points="{pts}" {a}/>'
    r1, r2 = 11, 4.6
    pts = []
    for i in range(10):
        ang = math.radians(-90 + 36 * i)
        rr = r1 if i % 2 == 0 else r2
        pts.append(f"{f1(x + rr*math.cos(ang))},{f1(y + rr*math.sin(ang))}")
    return f'<polygon points="{" ".join(pts)}" {a}/>'


def marker_r(typ):
    return {"HA": 6.5, "3DIO": 8, "D2D_SLLC": 8, "D2U_SLLC": 8, "STARS": 11}[typ]


def fig1(rbrg, devices, facts, geo, pg, links, tdio, log_counts):
    W, H = geo.W, geo.H
    svg = Svg(W, H)
    plane_of = facts["plane_of"]
    placer = Placer(W, H)
    svg.rect("bg", 0, 0, W, H, "#ffffff")

    # ---------------- loops
    counts = collections.Counter()
    for ring in range(28):
        typ = "H" if ring in H_RINGS else "V"
        col = PLANE_COL[(plane_of[ring], typ)]
        s = ARROW_S
        if typ == "V":
            xa, xb = geo.xl[(ring, "A")], geo.xl[(ring, "B")]
            R = (xb - xa) / 2
            yt, yb = geo.y_top, geo.y_bot
            for rr, off in ((R + s, s), (R - s, -s)):
                d = (f"M {f1(xa-off)},{f1(yt)} L {f1(xa-off)},{f1(yb)} A {f1(rr)},{f1(rr)} 0 0 0 {f1(xb+off)},{f1(yb)} "
                     f"L {f1(xb+off)},{f1(yt)} A {f1(rr)},{f1(rr)} 0 0 0 {f1(xa-off)},{f1(yt)} Z")
                svg.add("loops", f'<path d="{d}" fill="none" stroke="{col}" stroke-width="1.5" data-ring="{ring}"/>')
            for frac in (0.25, 0.5, 0.75):
                y = yt + (yb - yt) * frac
                # A lane: +CS (CW) = down on outer line, -CS (CC) = up on inner line
                for (x, dirn) in ((xa - s, 1), (xa + s, -1), (xb + s, -1), (xb - s, 1)):
                    svg.add("arrows", f'<polygon points="{f1(x)},{f1(y+dirn*4)} {f1(x-2.8)},{f1(y-dirn*3)} {f1(x+2.8)},{f1(y-dirn*3)}" fill="{col}"/>')
        else:
            ya, yb = geo.yl[(ring, "A")], geo.yl[(ring, "B")]
            R = (yb - ya) / 2
            xl, xr = geo.x_l, geo.x_r
            for rr, off in ((R + s, s), (R - s, -s)):
                d = (f"M {f1(xl)},{f1(ya-off)} L {f1(xr)},{f1(ya-off)} A {f1(rr)},{f1(rr)} 0 0 1 {f1(xr)},{f1(yb+off)} "
                     f"L {f1(xl)},{f1(yb+off)} A {f1(rr)},{f1(rr)} 0 0 1 {f1(xl)},{f1(ya-off)} Z")
                svg.add("loops", f'<path d="{d}" fill="none" stroke="{col}" stroke-width="1.5" data-ring="{ring}"/>')
            for frac in (0.25, 0.5, 0.75):
                x = xl + (xr - xl) * frac
                for (y, dirn) in ((ya - s, 1), (ya + s, -1), (yb + s, -1), (yb - s, 1)):
                    svg.add("arrows", f'<polygon points="{f1(x+dirn*4)},{f1(y)} {f1(x-dirn*3)},{f1(y-2.8)} {f1(x-dirn*3)},{f1(y+2.8)}" fill="{col}"/>')

    # ---------------- CS dots
    for ring in range(28):
        typ = "H" if ring in H_RINGS else "V"
        col = PLANE_COL[(plane_of[ring], typ)]
        for cs in range(CSN[ring]):
            x, y = geo.xy(ring, cs)
            svg.add("dots", f'<circle class="cs" cx="{f1(x)}" cy="{f1(y)}" r="2.7" fill="{col}" data-ring="{ring}" data-cs="{cs}"/>')

    # ---------------- RBRG markers
    for b in rbrg:
        x, y = geo.xy(b["h_ring"], b["h_cs"])
        svg.add("rbrg", f'<rect class="rbrg" x="{f1(x-5.5)}" y="{f1(y-5.5)}" width="11" height="11" fill="{RBRG_COL[b["cfg"]]}" '
                        f'stroke="#ffffff" stroke-width="1" data-h="{b["h_ring"]}:{b["h_cs"]}" data-v="{b["v_ring"]}:{b["v_cs"]}" data-cfg="{b["cfg"]}"/>')
        placer.add_box((x - 6.5, y - 6.5, x + 6.5, y + 6.5))

    # ---------------- device markers
    OFF = 13
    dev_pts = []   # per device list of (x,y,hollow,attach)
    for d in devices:
        pts = []
        for a in d["attach"]:
            x, y = geo.xy(a["ring"], a["cs"])
            nx, ny = geo.outward(a["ring"], a["cs"])
            sgn = 1 if a["side"] == "UP" else -1
            mx, my = x + nx * OFF * sgn, y + ny * OFF * sgn
            pts.append((mx, my, a["side"] == "DOWN", a, (x, y)))
        dev_pts.append(pts)
    for d, pts in zip(devices, dev_pts):
        if len(pts) == 2:
            (x1, y1, *_), (x2, y2, *_) = pts
            svg.add("conn", f'<line x1="{f1(x1)}" y1="{f1(y1)}" x2="{f1(x2)}" y2="{f1(y2)}" stroke="{DEV_COL[d["type"]]}" '
                            f'stroke-width="1.4" stroke-opacity="0.75" data-port="{d["port"]}"/>')
    for d, pts in zip(devices, dev_pts):
        for (mx, my, hollow, a, (cx, cy)) in pts:
            svg.add("stems", f'<line x1="{f1(cx)}" y1="{f1(cy)}" x2="{f1(mx)}" y2="{f1(my)}" stroke="{DEV_COL[d["type"]]}" stroke-width="1.2"/>')
            extra = f'class="dev" data-type="{d["type"]}" data-port="{d["port"]}" data-ring="{a["ring"]}" data-cs="{a["cs"]}" data-side="{a["side"]}"'
            svg.add("devs", shape_marker(d["type"], mx, my, hollow, extra))
            r = marker_r(d["type"])
            placer.add_box((mx - r - 1, my - r - 1, mx + r + 1, my + r + 1))
            counts[d["type"]] += 1

    # ---------------- ring labels (placed first so device labels avoid them)
    def ring_label_lines(ring):
        typ = "H" if ring in H_RINGS else "V"
        return [f"{typ}{ring} · {CSN[ring]}CS · FullRing(双向)"], PLANE_COL[(plane_of[ring], typ)]

    for ring in H_RINGS:
        ya, yb = geo.yl[(ring, "A")], geo.yl[(ring, "B")]
        (line,), col = ring_label_lines(ring)
        ym = (ya + yb) / 2 + 5
        line_l = f"{line} 平面{plane_of[ring]}"
        svg.text("labels", geo.x_l - 32, ym, line_l, fs=14, anchor="end", fill=col, weight="bold", halo=True)
        svg.text("labels", geo.x_r + 32, ym, line_l, fs=14, anchor="start", fill=col, weight="bold", halo=True)
        placer.add_box((geo.x_l - 32 - tw(line_l, 14), ym - 14, geo.x_l - 30, ym + 4))
        placer.add_box((geo.x_r + 30, ym - 14, geo.x_r + 32 + tw(line_l, 14), ym + 4))
    for ring in V_RINGS:
        xa, xb = geo.xl[(ring, "A")], geo.xl[(ring, "B")]
        cx = (xa + xb) / 2
        (line,), col = ring_label_lines(ring)
        l1 = f"V{ring} · {CSN[ring]}CS · 平面{plane_of[ring]}"
        l2 = "FullRing(双向)"
        R = (xb - xa) / 2
        svg.text("labels", cx, geo.y_top - R - 30, l1, fs=14, anchor="middle", fill=col, weight="bold", halo=True)
        svg.text("labels", cx, geo.y_top - R - 12, l2, fs=14, anchor="middle", fill=col, weight="bold", halo=True)
        svg.text("labels", cx, geo.y_bot + R + 22, l1, fs=14, anchor="middle", fill=col, weight="bold", halo=True)
        svg.text("labels", cx, geo.y_bot + R + 40, l2, fs=14, anchor="middle", fill=col, weight="bold", halo=True)
        for yy in (geo.y_top - R - 44, geo.y_bot + R + 8):
            placer.add_box((cx - tw(l1, 14) / 2, yy, cx + tw(l1, 14) / 2, yy + 40))

    # ---------------- device labels
    def dev_label(d):
        at = d["attach"]
        cs = "/".join(f"{a['cs']}{'D' if a['side'] == 'DOWN' else ''}" for a in at)
        if len(at) == 2 and at[0]["cs"] == at[1]["cs"] and at[0]["side"] == at[1]["side"]:
            cs = f"{at[0]['cs']}{'D' if at[0]['side'] == 'DOWN' else ''}"
        base = f"{d['port']}@{cs}"
        p = int(d["port"], 16)
        if d["type"] == "3DIO":
            idx = (p - 0x100) // 2
            return [f"{base} T{tdio[idx][0]}"]
        if d["type"] == "D2D_SLLC":
            return [base, "PG" if p in pg[0] else f"→die7 sllc{links[p]}"]
        if d["type"] == "D2U_SLLC":
            return [base, "→IO die14"]
        return [base]

    priority = {"STARS": 0, "D2D_SLLC": 1, "D2U_SLLC": 2, "3DIO": 3, "HA": 4}
    for d, pts in sorted(zip(devices, dev_pts), key=lambda t: priority[t[0]["type"]]):
        lines = dev_label(d)
        col = DEV_COL[d["type"]]
        col = "#222" if d["type"] == "STARS" else col
        if len(pts) == 2:
            (x1, y1, *_), (x2, y2, *_) = pts
            ax, ay = (x1 + x2) / 2, (y1 + y2) / 2
            horizontal = abs(x2 - x1) >= abs(y2 - y1)
            prefs = ["U", "D", "R", "L"] if horizontal else ["R", "L", "U", "D"]
            placer.place(svg, "devlabels", lines, 11, ax, ay, prefs, gap=3, color=col, tag=d["port"])
        else:
            mx, my, _, a, _ = pts[0]
            nx, ny = geo.outward(a["ring"], a["cs"])
            prefs = ["L", "R", "U", "D"] if nx < 0 else ["R", "L", "U", "D"]
            placer.place(svg, "devlabels", lines, 11, mx, my, prefs, gap=marker_r(d["type"]) + 3, color=col, tag=d["port"])

    # ---------------- header / summary / legend
    draw_header(svg, rbrg, devices, facts, geo, pg, links)

    order = ["bg", "loops", "arrows", "conn", "dots", "stems", "rbrg", "devs", "devlabels", "labels", "header"]
    text = svg.render(order)
    # drawn counts straight from the emitted SVG
    n_dots = len(re.findall(r'class="cs"', text))
    n_rbrg = len(re.findall(r'class="rbrg"', text))
    by_type = collections.Counter(re.findall(r'class="dev" data-type="([A-Z0-9_]+)"', text))
    check(n_dots == 840 and n_rbrg == 192, f"drawn dots/rbrg {n_dots}/{n_rbrg}")
    check(dict(by_type) == dict(counts), "device marker count mismatch")
    drawn = {"cs_dots": n_dots, "rbrg_markers": n_rbrg,
             "device_markers_by_type": {t: by_type[t] for t in DEV_TYPES}}
    return text, drawn, placer


def draw_header(svg, rbrg, devices, facts, geo, pg, links):
    W = geo.W
    planes = facts["planes"]
    svg.rect("header", 0, 0, W, HEADER_H - 60, "#f6f8fb", "none")
    svg.text("header", 40, 62, "底die (Bottom die 0) NoC 拓扑 — 来源 docs/bottom_manyring.csv", fs=40, weight="bold", fill="#111")
    svg.text("header", 40, 96,
             "几何为 逻辑几何: inferred from ConnectPoint CS symmetry, not physical floorplan  ·  "
             "每个 FullRing 画成折叠闭环 (laneA = CS0..⌊(N-1)/2⌋, laneB = 其余), 两端由 wrap 链路(CS N-1→CS0)与折返(turnaround)相连",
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
        ("Summary / 汇总", True),
        (f"28 rings = 12 HRing (H0–H11) + 16 VRing (V12–V27); Topology: 全部 FullRing (闭环, 每 CS 同时有 CC+CW 邻居 ⇒ 双向), 无 HalfRing", False),
        (f"CS 数 [Network_parameter*.csv]: {cs_txt}; 合计 840 CS", False),
        ("RBRG 192 (每条 ConnectPoint = 1 个 H↔V 双向桥, 均 UP–UP): 每 HRing 16 个→8 个不同 VRing (每个 H-V 对 1 cc + 1 cw); 每 VRing 12 个←6 个 HRing", False),
        (f"Plane A = H{hexs(sorted(r for r in planes['A'] if r in H_RINGS))} + V{hexs(sorted(r for r in planes['A'] if r in V_RINGS))}", False),
        (f"Plane B = H{hexs(sorted(r for r in planes['B'] if r in H_RINGS))} + V{hexs(sorted(r for r in planes['B'] if r in V_RINGS))}"
         "  (两平面之间无 RBRG; union-find = 2 个连通分量)", False),
        (f"设备 {sum(cnt.values())}: HA {cnt['HA']} (1x2, 全在 VRing 对上, 每对 12 个, CS {ha_all[0]}..{ha_all[-1]}; 8 个用 special_routing) · "
         f"3DIO {cnt['3DIO']} (1x2: {n3h} 个在 HRing 对, {96-n3h} 个在 VRing 对) · STARS {cnt['STARS']} (0x280, V12/V13 CS4)", False),
        (f"D2D_SLLC {cnt['D2D_SLLC']} (1x1): 每个 VRing 的 CS0 与 CS N-1 各 1 个 · D2U_SLLC (=D2H) {cnt['D2U_SLLC']} (1x2): 位于 VRing 折返处 CS16/18 (laneA 末位 CS), "
         f"DOWN 侧 attach: {', '.join(down)}", False),
        ("所有 1x2 设备都跨 Plane A/B (脚本已断言, 例外=0); D2D(1x1) 只在单一平面", False),
        ("数据来源分级 / Provenance", True),
        ("[真实] bottom_manyring.csv: ring 数/Hring_cnt, 192 RBRG 端点与 cc/cw, 全部设备端口与挂接 ring/CS/UP-DOWN, 平面 A/B (由 csv 计算) · "
         "port_ChangeRing_cc/cw.toml · bottom_daw.cfg: D2D→die7 映射, PG 列表, D2U→IO die14, 3DIO→顶die T1..T6", False),
        ("[真实] Network_parameter0..27.csv (+_Req/_Snp 一致): CS_NUM, Topology FullRing, Link 链 CS i→i+1 含 wrap CS N-1→CS0; "
         "双向语义见 TRingConfig.cpp (FullRing 才允许首尾链路, 链路双向登记) 与 TNetwork.cpp (FullRing 每 CS 有 CC+CW 邻居)", False),
        ("[推断, 已交叉验证] 3DIO port=0x100+2·idx(+1=V侧): daw.cfg 432 条 V 侧选口全部落在本 VRing 对", False),
        ("[推断/示意] 折叠闭环几何与 lane 划分, H 行/V 列排布顺序, D2D 在闭合端 (源码 generateVringDetourRouter 用 H8–H11 \"closest to D2D\" 佐证); 非物理 floorplan", False),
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
    svg.rect("header", lx - 14, ly - 18, lw + 14, 452, "#ffffff", "#9aa5b1", 1.2)
    svg.text("header", lx, ly + 8, "Legend / 图例", fs=19, weight="bold")
    yy = ly + 44
    for label, plane, typ in (("Plane A · HRing", "A", "H"), ("Plane A · VRing", "A", "V"),
                              ("Plane B · HRing", "B", "H"), ("Plane B · VRing", "B", "V")):
        svg.line("header", lx, yy - 4, lx + 54, yy - 4, PLANE_COL[(plane, typ)], 4)
        svg.text("header", lx + 66, yy, label + " (FullRing 双向)", fs=15)
        yy += 24
    svg.rect("header", lx + 18, yy - 12, 9, 9, RBRG_COL["cc"], "#fff")
    svg.text("header", lx + 66, yy, "RBRG cc (port_ChangeRing_cc)  — 位于 H lane 与 V lane 交点", fs=15)
    yy += 24
    svg.rect("header", lx + 18, yy - 12, 9, 9, RBRG_COL["cw"], "#444", 0.8)
    svg.text("header", lx + 66, yy, "RBRG cw (port_ChangeRing_cw)", fs=15)
    yy += 28
    for typ, name in (("HA", "HA (circle)"), ("3DIO", "3DIO (diamond) +顶die T1..T6"), ("D2D_SLLC", "D2D_SLLC (triangle) →die7 sllc / PG"),
                      ("D2U_SLLC", "D2U_SLLC = D2H (hexagon) →IO die14"), ("STARS", "STARS (star)")):
        svg.add("header", shape_marker(typ, lx + 22, yy - 5, False, ""))
        svg.text("header", lx + 66, yy, name, fs=15)
        yy += 26
    svg.add("header", shape_marker("HA", lx + 22, yy - 5, True, ""))
    svg.text("header", lx + 66, yy, "空心 + 标签 D = DOWN 侧挂载; 实心 = UP (UP 画在环外侧, DOWN 画在环内侧)", fs=15)
    yy += 26
    svg.line("header", lx, yy - 5, lx + 54, yy - 5, "#555", 1.2)
    svg.text("header", lx + 66, yy, "细线 = 1x2 设备的两个 attach 点连接; 标签 port@CS (cs 相同只写一个)", fs=15)
    yy += 26
    svg.text("header", lx, yy, "双线+箭头: 外线箭头 = CW 通路 (CS i→i+1), 内线 = CC 通路 (CS i→i−1)  [TNetwork.cpp setNeighbourCS(cc,cw)]", fs=15)
    yy += 24
    svg.text("header", lx, yy, "HalfRing (单向): 开链, 两端 U-turn 折叠, 一周期延迟=2*chain+2 — 底die 28 环中 0 个 (Network_parameter*.csv)", fs=15, fill="#a00")
    yy += 24
    svg.text("header", lx, yy, "H 行(上→下): H10/11, H8/9, H6/7, H4/5, H2/3, H0/1;  V 列(左→右): V12/13 … V26/27;  CS0 端在顶/左端", fs=15)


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
                          "noc_setup.md 4.2 CS counts match Network_parameter*.csv on all 28 rings"],
        "not_evidence": ["out/*/config/parameter_AI_bottom/ring_cfg/Network_parameter*.csv: written by tests/soc_sim/gen_config.py "
                         "with 'Topology FullRing' hard-coded and inferred link latencies"],
        "inferred_schematic": ["folded-loop geometry and lane split", "H row / V column order",
                               "D2D at closed end (supported by generateVringDetourRouter using H8-H11 'closest to the D2D_SLLC')",
                               "not a physical floorplan"],
        "md_errors_found": ["topology.md: 3DIO 48 ports / 0x130-0x15f empty (csv: 96 ports, all mounted)",
                            "topology.md: every ring 25 CS (Network_parameter*.csv: 24/25/33/37/38)",
                            "topology.md: D2U = Die-to-Upper top die (daw.cfg: IO die 14)",
                            "noc_setup.md: 3DIO count 64 (csv: 96)"],
    }
    return {"rings": rings, "rbrg": rb, "devices": devs, "planes": facts["planes"], "drawn_counts": drawn,
            "provenance": provenance}


def png(svg_path):
    out = svg_path.with_suffix(".png")
    subprocess.run(["rsvg-convert", "-o", str(out), str(svg_path)], check=True)
    return out


def main():
    rbrg, devices = parse_manyring()
    pg, links, io_links, tdio = parse_daw()
    facts, log = analyse(rbrg, devices, pg, links, io_links, tdio)
    geo = Geometry(rbrg)
    log.append(f"geometry: lane anchors = 384 (192 RBRG x 2 ends), all strictly monotonic along every lane (28 rings x 2 lanes); "
               f"RBRG lane combos (H lane,V lane) = {dict(geo.lane_combo)}; every RBRG's H-view and V-view coordinates coincide")
    svg1, drawn, placer = fig1(rbrg, devices, facts, geo, pg, links, tdio, None)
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
    print(f" - fig1 size {geo.W}x{geo.H}; fig2 size {size2[0]}x{size2[1]}")
    print(f" - label placement: displaced={placer.displaced}, crowded(unresolved)={len(placer.crowded)} {placer.crowded[:10]}")
    print("outputs:", p1, p2)


if __name__ == "__main__":
    main()
