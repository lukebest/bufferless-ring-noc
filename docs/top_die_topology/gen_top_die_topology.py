#!/usr/bin/env python3
"""Generate the TOP-die (AI top die, shared by 12 dies) NoC topology figure.

The rings, CS, devices and link latencies come from the real top-die ring_cfg in docs/top_ring_cfg/ring_cfg
(copy of parameter_AI_top/ring_cfg; --top-cfg DIR overrides it). Every drawn fact is tagged with its evidence tier:

  [真实 top ring_cfg] docs/top_ring_cfg/ring_cfg: manyring.csv, Network_parameter<N>.csv(+_Dat)
  [真实 cfg]    docs/bottom_daw.cfg: COB_Port_List (16 COC ports 0x40..0x4f per top die), 3Dio_link_connect (96 links)
  [源码]        src/TMultiRing.cpp devTypeByPort (top die: port<0x40 AIC, 0x40..0x7f COC; no 3DIO type),
                src/TNetwork.cpp ~165 (reserved COC slots on the Dat static leaf-tag CS)
  [md 未确认]   docs/noc_setup.md section 3 (parsed from the md tables, line numbers cited); cross-checked against
                the real ring_cfg, and the only data tier when that directory is missing
  [推断]        derived by reasoning (stated in the provenance)
  [md 冲突/错误] places where the md files contradict each other / the source

Outputs (default: this directory, or --out DIR):
  top_die_noc_topology.svg/.png   the figure
  top_die_topology_facts.json     machine-readable facts

python3 stdlib only; the PNG is rendered with rsvg-convert.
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
BOTTOM_FACTS = DOCS / "bottom_die_topology" / "bottom_die_topology_facts.json"
DEFAULT_TOP_CFG = DOCS / "top_ring_cfg" / "ring_cfg"

FONT = "Noto Sans CJK SC, Noto Sans CJK TC, sans-serif"
TOP_DIES = [1, 2, 3, 4, 5, 6, 8, 9, 10, 11, 12, 13]
RING_COL = {0: "#17479e", 1: "#b3430a"}
DEV_COL = {"AIC": "#1098ad", "COC": "#2f9e44"}
DIO_COL = "#8e44ad"
LINK_COL = "#5c677d"
TIER = {  # key -> (label, colour)
    "real": ("真实 cfg", "#2b8a3e"),
    "real_dir": ("真实 top ring_cfg", "#2b8a3e"),
    "src": ("源码", "#1864ab"),
    "md": ("md 未确认", "#d9480f"),
    "inf": ("推断", "#862e9c"),
    "conf": ("md 冲突/错误", "#c92a2a"),
}


def fail(msg):
    raise AssertionError(msg)


def check(cond, msg):
    if not cond:
        fail(msg)


# ----------------------------------------------------------------------------
# svg helpers
# ----------------------------------------------------------------------------
def esc(s):
    return html.escape(str(s), quote=True)


def tw(s, fs):
    return sum(fs * (1.0 if (ord(c) > 0x2E80 or 0x2190 <= ord(c) <= 0x21FF or 0x25A0 <= ord(c) <= 0x25FF or ord(c) in (0x2020, 0x00B7)) else 0.6)
               for c in s)


def f1(x):
    return f"{x:.1f}"


def overlap(a, b, pad=0.0):
    return not (a[2] + pad <= b[0] or b[2] + pad <= a[0] or a[3] + pad <= b[1] or b[3] + pad <= a[1])


def rdist(a, b):
    return math.hypot(max(b[0] - a[2], a[0] - b[2], 0.0), max(b[1] - a[3], a[1] - b[3], 0.0))


class Svg:
    def __init__(self, W, H):
        self.W, self.H = W, H
        self.layers = collections.defaultdict(list)
        self.items = []          # (kind, key, bbox) of every solid object / text, for the self-checks

    def add(self, layer, s):
        self.layers[layer].append(s)

    def reg(self, kind, key, bb):
        self.items.append((kind, key, bb))

    def rect(self, layer, x, y, w, h, fill="none", stroke="none", sw=1, extra=""):
        self.add(layer, f'<rect x="{f1(x)}" y="{f1(y)}" width="{f1(w)}" height="{f1(h)}" fill="{fill}" stroke="{stroke}" stroke-width="{sw}" {extra}/>')

    def line(self, layer, x1, y1, x2, y2, stroke="#000", sw=1, extra=""):
        self.add(layer, f'<line x1="{f1(x1)}" y1="{f1(y1)}" x2="{f1(x2)}" y2="{f1(y2)}" stroke="{stroke}" stroke-width="{sw}" {extra}/>')

    def text(self, layer, x, y, s, fs=16, anchor="start", fill="#000", weight="normal", extra="", kind="text", key=None, halo=False):
        w = tw(s, fs)
        x0 = {"start": x, "end": x - w, "middle": x - w / 2}[anchor]
        bb = (x0, y - 0.8 * fs, x0 + w, y + 0.25 * fs)
        if kind:
            self.reg(kind, key if key is not None else s, bb)
        base = f'x="{f1(x)}" y="{f1(y)}" font-size="{fs}" text-anchor="{anchor}" font-weight="{weight}"'
        if halo:
            self.add(layer, f'<text {base} fill="#fff" stroke="#fff" stroke-width="3.2" stroke-linejoin="round">{esc(s)}</text>')
        self.add(layer, f'<text {base} fill="{fill}" {extra}>{esc(s)}</text>')
        return bb

    def render(self, order):
        out = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{self.W}" height="{self.H}" viewBox="0 0 {self.W} {self.H}" font-family="{FONT}">']
        for layer in order:
            out.append(f'<g id="{layer}">')
            out.extend(self.layers.get(layer, []))
            out.append("</g>")
        out.append("</svg>")
        return "\n".join(out)


def wrap_text(s, fs, width):
    toks = re.findall(r"[A-Za-z0-9_./\[\]()<>=,;:+*#@%&'\"|\\-]+|\s+|.", s)
    out, cur = [], ""
    for t in toks:
        if tw(cur + t, fs) > width and cur.strip():
            out.append(cur.rstrip())
            cur = "" if t.isspace() else t
        else:
            cur += t
    if cur.strip():
        out.append(cur.rstrip())
    return out


# ----------------------------------------------------------------------------
# 1. parsing: noc_setup.md section 3 (md tables), bottom_daw.cfg (real), optional real top cfg
# ----------------------------------------------------------------------------
def parse_md(path):
    """Parse the tables / statements of noc_setup.md section 3 (Top Die NoC Setup). Nothing is hard-coded: every number comes from the md."""
    lines = path.read_text(encoding="utf-8").splitlines()
    start = next(i for i, l in enumerate(lines) if l.startswith("## 3. Top Die NoC Setup"))
    end = next(i for i in range(start + 1, len(lines)) if lines[i].startswith("## "))
    sec = [(i + 1, lines[i]) for i in range(start, end)]
    md = dict(file="docs/noc_setup.md", section=(start + 1, end), line={}, aic_rows=[], coc_rows=[], portIdGroup={})

    def first(rx, key, grp=1, conv=int):
        for ln, t in sec:
            m = re.search(rx, t)
            if m:
                md["line"][key] = ln
                return conv(m.group(grp))
        fail(f"noc_setup.md section 3: pattern {rx!r} not found")

    md["ring_cnt"] = first(r"^ring_cnt\s+(\d+)", "ring_cnt")
    md["hring_cnt"] = first(r"^Hring_cnt\s+(\d+)", "hring_cnt")
    res = {}
    for ln, t in sec:
        if "for RBIST" in t:
            md["line"]["reserved"] = ln
            res = {int(a): b for a, b in re.findall(r"CS(\d+) for (\w+)", t)}
    check(res, "reserved-CS comment not found")
    md["reserved"] = res
    md["cs_num"] = first(r"^CS_NUM\s+(\d+)", "cs_num")
    nl = first(r"^Node_list\s+([\d\s.]+)$", "node_list", conv=lambda s: [int(x) for x in re.findall(r"\d+", s)])
    md["node_list_last"] = max(nl)
    md["topology"] = first(r"^Topology\s+(\w+)", "topology", conv=str)
    for ln, t in sec:
        if "weighted_latency" in t and "CS9-CS10" in t:
            md["line"]["weighted"] = ln
            md["weighted0_links"] = [(int(a), int(b)) for a, b in re.findall(r"CS(\d+)-CS(\d+)", t)]
            m = re.search(r"链路延迟\s*(\d+)~(\d+)", t)
            md["link_latency"] = (int(m.group(1)), int(m.group(2))) if m else None
    check("weighted0_links" in md, "weighted_latency statement not found")
    md["leaf_cc"] = first(r"sta_leaf_tag_cc_cs\s+([\d ]+)", "leaf_cc", conv=lambda s: [int(x) for x in s.split()])
    md["leaf_cw"] = first(r"sta_leaf_tag_cw_cs\s+([\d ]+)", "leaf_cw", conv=lambda s: [int(x) for x in s.split()])
    for ln, t in sec:
        m = re.search(r"\*\*(\d+) 个 AIC\*\*", t) or re.search(r"(\d+) 个 AIC、每个 AIC", t)
        if m:
            md["aic_count_md"], md["line"]["aic_count"] = int(m.group(1)), ln
        m = re.search(r"\*\*(\d+) 个 COC\*\*", t)
        if m:
            md["coc_count_md"], md["line"]["coc_count"] = int(m.group(1)), ln
        if "UP 端口" in t and "挂载" in t:
            md["side_up_stated"], md["line"]["up"] = True, ln
        m = re.match(r"\s*portIdGroup\s+(\d+)\s+(0x[0-9a-fA-F]+)\s+(0x[0-9a-fA-F]+)", t)
        rows = [m.groups()] if m else (
            re.findall(r"\|\s*(\d+)\s*\|\s*(0x[0-9a-fA-F]+)\s+(0x[0-9a-fA-F]+)\s*\|", t) if t.startswith("|") else [])
        for g, a, b in rows:
            md["portIdGroup"][int(g)] = (int(a, 16), int(b, 16))
            md["line"].setdefault("portIdGroup", ln)
        m = re.search(r"ai_core_port_list\s+(0x[0-9a-fA-F]+)\s+\.\.\.\s+(0x[0-9a-fA-F]+)", t)
        if m:
            md["ai_core_port_list"], md["line"]["ai_core_port_list"] = (int(m.group(1), 16), int(m.group(2), 16)), ln
        m = re.match(r"\s*port_cnt_per_aic\s+(\d+)", t)
        if m:
            md["port_cnt_per_aic"], md["line"]["port_cnt_per_aic"] = int(m.group(1)), ln
    check(md.get("side_up_stated"), "md statement 'all devices attach via UP' not found")
    # tables
    cur = None
    for ln, t in sec:
        if t.startswith("| AIC 端口"):
            cur, md["line"]["aic_table"] = "aic_rows", ln
            continue
        if t.startswith("| COC 端口"):
            cur, md["line"]["coc_table"] = "coc_rows", ln
            continue
        if cur and t.startswith("|"):
            cells = [c.strip() for c in t.strip().strip("|").split("|")]
            if len(cells) == 3 and not set(cells[0]) <= set("-: "):
                ports = [int(x, 16) for x in re.findall(r"0x[0-9a-fA-F]+", cells[0])]
                cs = [int(x) for x in re.findall(r"\d+", cells[2])]
                check(len(ports) == len(cs), f"md table row {ln}: {len(ports)} ports vs {len(cs)} CS")
                md[cur].append(dict(line=ln, ports=ports, ring=int(cells[1]), cs=cs))
        elif cur and not t.startswith("|"):
            cur = None
    check(len(md["aic_rows"]) == 4 and len(md["coc_rows"]) == 4, "md device tables: expected 4 AIC rows + 4 COC rows")
    return md


def parse_daw_top(path):
    """COB_Port_List (COC ports of every top die) and the 96 3Dio_link_connect lines of bottom_daw.cfg (all real)."""
    cob, links = {}, []
    for ln, line in enumerate(path.read_text().splitlines(), 1):
        t = line.split("#", 1)[0].split()
        if not t:
            continue
        if t[0] == "COB_Port_List":
            for x in t[1:]:
                v = int(x, 16)
                cob.setdefault(v >> 16, []).append(v & 0xFFFF)
            cob_line = ln
        elif t[0] == "3Dio_link_connect":
            check(len(t) == 7, f"daw.cfg line {ln}: 3Dio_link_connect fields {len(t)}")
            sd, si, td, ti, cb, cp = (int(x) for x in t[1:7])
            links.append(dict(bottom_die=sd, bottom_idx=si, top_die=td, top_io=ti, coalesce_buf=cb, coalesce_port=cp, line=ln))
    check(sorted(cob) == TOP_DIES, f"COB_Port_List top dies {sorted(cob)}")
    for d, ports in cob.items():
        check(sorted(ports) == list(range(0x40, 0x50)), f"COB_Port_List die {d}: ports {[hex(p) for p in sorted(ports)]}")
    check(len(links) == 96, f"3Dio_link_connect count {len(links)}")
    for l in links:
        base = {0: 1, 7: 8}.get(l["bottom_die"])
        check(base is not None, f"3Dio_link_connect from bottom die {l['bottom_die']}")
        check(l["top_die"] == base + l["bottom_idx"] // 8 and l["top_io"] == l["bottom_idx"] % 8, f"daw.cfg line {l['line']}: link mapping")
        check(l["coalesce_buf"] == l["top_io"] and l["coalesce_port"] == 0, f"daw.cfg line {l['line']}: coalesce buf/port")
    check(len({(l["bottom_die"], l["bottom_idx"]) for l in links}) == 96 and len({(l["top_die"], l["top_io"]) for l in links}) == 96, "3DIO links not one-to-one")
    return cob, links


def parse_real_cfg(d):
    """Real top-die config: manyring.csv + Network_parameter<N>.csv(+_Dat) (same formats as the bottom die)."""
    mr = d / "manyring.csv"
    ring_cnt = hring_cnt = None
    devs, groups, reserved, line = [], {}, {}, {}
    for ln, raw in enumerate(mr.read_text().splitlines(), 1):
        if "for RBIST" in raw:
            reserved = {int(a): b for a, b in re.findall(r"CS(\d+) for (\w+)", raw)}
            line["reserved"] = ln
        t = raw.split("#", 1)[0].split()
        if not t:
            continue
        if t[0] == "ring_cnt":
            ring_cnt, line["ring_cnt"] = int(t[1]), ln
        elif t[0] == "Hring_cnt":
            hring_cnt, line["hring_cnt"] = int(t[1]), ln
        elif t[0] == "portIdGroup":
            groups[int(t[1])] = tuple(int(x, 16) for x in t[2:])
            line.setdefault("portIdGroup", ln)
        elif t[0] == "ConnectDev":
            typ, port, body = t[1], int(t[2], 16), t[3:-1]
            check(len(body) in (12, 24), f"{mr.name}:{ln}: ConnectDev body length {len(body)}")
            att = []
            for a in range(len(body) // 12):
                trip = [(int(body[12 * a + 3 * i]), int(body[12 * a + 3 * i + 1]), body[12 * a + 3 * i + 2]) for i in range(4)]
                check(len(set(trip)) == 1, f"{mr.name}:{ln}: per-channel triples differ")
                att.append(dict(ring=trip[0][0], cs=trip[0][1], side=trip[0][2]))
            devs.append(dict(type=typ, port=port, attach=att, line=ln))
    check(reserved, f"{mr.name}: reserved-CS comment ('CS9 for RBIST ...') not found")
    rings = {}
    for r in range(ring_cnt):
        p = d / f"Network_parameter{r}.csv"
        n = topo = nodes = None
        chain, links = [], []
        for ln, raw in enumerate(p.read_text().splitlines(), 1):
            body = raw.split("#", 1)[0].strip()
            if body.startswith("CS_NUM"):
                n = int(body.split()[1])
            elif body.startswith("Node_list"):
                nodes = [int(x) for x in body.split()[1:]]
            elif body.startswith("Topology"):
                topo = body.split()[1]
            elif body.startswith("Link"):
                m = re.fullmatch(r"Link\s*\(?\s*CS\s+(\d+)\s+(\d+)\s*\)?\s*\(?\s*CS\s+(\d+)\s+(\d+)\s*\)?\s+(\d+)(?:\s+(\d+))?", body)
                check(m, f"{p.name}: bad Link line {body!r}")
                chain.append(tuple(int(x) for x in m.groups()[:4]))
                lat = int(m.group(5))
                links.append(dict(src=int(m.group(1)), dst=int(m.group(3)), latency=lat,
                                  weighted=int(m.group(6)) if m.group(6) is not None else lat, line=ln))
        check(nodes == list(range(n)), f"{p.name}: Node_list is not 0..{n - 1}")
        hops = n if topo == "FullRing" else n - 1
        check(chain == [(i, 1, (i + 1) % n, 0) for i in range(hops)], f"{p.name}: Link chain does not match {topo}")
        leaf = {}
        pd = d / f"Network_parameter{r}.csv_Dat"
        if pd.exists():
            for ln, raw in enumerate(pd.read_text().splitlines(), 1):
                t = raw.split("#", 1)[0].split()
                if t and t[0] in ("sta_leaf_tag_cc_cs", "sta_leaf_tag_cw_cs"):
                    leaf[t[0][13:15]] = [int(x) for x in t[1:]]
                    leaf[t[0][13:15] + "_line"] = ln
        rings[r] = dict(cs_num=n, topology=topo, links=links, file=p.name, leaf=leaf)
    check(all([(l["latency"], l["weighted"]) for l in v["links"]] == [(l["latency"], l["weighted"]) for l in rings[0]["links"]]
              for v in rings.values()), "real cfg: the two rings have different link tables")
    check(all({k: v for k, v in x["leaf"].items() if not k.endswith("_line")} == {k: v for k, v in rings[0]["leaf"].items() if not k.endswith("_line")}
              for x in rings.values()), "real cfg: the two rings have different Dat leaf-tag CS")
    try:
        rel = d.resolve().relative_to(REPO).as_posix()
    except ValueError:
        rel = str(d)
    return dict(dir=d, rel=rel, ring_cnt=ring_cnt, hring_cnt=hring_cnt, devices=devs, portIdGroup=groups, rings=rings,
                reserved=reserved, line=line)


def find_line(path, rx):
    try:
        for ln, t in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            if re.search(rx, t):
                return ln
    except OSError:
        pass
    return None


# ----------------------------------------------------------------------------
# 2. model
# ----------------------------------------------------------------------------
def build_model(md, real):
    """Rings, devices (one node per port), AIC cores (inferred pairing), COC groups, reserved CS."""
    M = dict(md_used=True, real_used=real is not None, notes=[], crosscheck=[])
    if real is None:
        data_tier = "md"
        rings = {r: dict(id=r, cs_num=md["cs_num"], topology=md["topology"]) for r in range(md["ring_cnt"])}
        devs = []
        for typ, rows in (("AIC", md["aic_rows"]), ("COC", md["coc_rows"])):
            for row in rows:
                for port, cs in zip(row["ports"], row["cs"]):
                    devs.append(dict(type=typ, port=port, ring=row["ring"], cs=cs, side="UP", src_line=row["line"]))
        other = []
        groups_real = {}
    else:
        data_tier = "real_dir"
        rings = {r: dict(id=r, cs_num=v["cs_num"], topology=v["topology"]) for r, v in real["rings"].items()}
        devs, other = [], []
        for d in real["devices"]:
            if d["type"] in ("AIC", "COC"):
                check(len(d["attach"]) == 1, f"real cfg: {d['type']} {hex(d['port'])} is not 1x1")
                a = d["attach"][0]
                devs.append(dict(type=d["type"], port=d["port"], ring=a["ring"], cs=a["cs"], side=a["side"], src_line=d["line"]))
            else:
                other.append(dict(type=d["type"], port=d["port"], attach=d["attach"], line=d["line"]))
        groups_real = real["portIdGroup"]
    check(sorted(rings) == [0, 1] and all(r["cs_num"] == 21 and r["topology"] == "FullRing" for r in rings.values()),
          "this figure is built for 2 FullRing rings x 21 CS")
    for r in rings.values():
        r["tier"] = data_tier
    cnt = collections.Counter(d["type"] for d in devs)
    check(cnt["AIC"] == 20 and cnt["COC"] == 16, f"device counts {dict(cnt)} (expected 20 AIC ports + 16 COC ports)")
    check(len({(d["ring"], d["cs"]) for d in devs}) == len(devs), "two AIC/COC ports on one (ring, cs)")
    for d in devs:
        check(d["ring"] == d["port"] % 2, f"{d['type']} {hex(d['port'])}: even ports must sit on ring0, odd on ring1")
        check(d["cs"] < 21 and d["side"] in ("UP", "DOWN"), f"{hex(d['port'])}: cs/side")
        d["tier"] = data_tier
    by_port = {d["port"]: d for d in devs}
    # AIC core k = ports 2k (ring0) + 2k+1 (ring1) at the same CS   [inferred]
    cores = []
    for k in range(10):
        a, b = by_port[2 * k], by_port[2 * k + 1]
        check(a["cs"] == b["cs"] and a["type"] == b["type"] == "AIC", f"AIC core {k}: ports {2 * k}/{2 * k + 1} not at the same CS")
        cores.append(dict(core=k, ports=[2 * k, 2 * k + 1], cs=a["cs"], tier="inf"))
    check(sorted(c["cs"] for c in cores) == sorted({d["cs"] for d in devs if d["type"] == "AIC"}), "AIC core CS set")
    # COC portIdGroup g = (0x40+2g, 0x41+2g)
    groups = []
    md_groups = md["portIdGroup"]
    for g in range(8):
        pair = (0x40 + 2 * g, 0x41 + 2 * g)
        if g in md_groups:
            check(md_groups[g] == pair, f"md portIdGroup {g} = {md_groups[g]} differs from the pattern {pair}")
        if g in groups_real:
            check(tuple(groups_real[g]) == pair, f"real portIdGroup {g} = {groups_real[g]} differs from the pattern {pair}")
        a, b = by_port[pair[0]], by_port[pair[1]]
        check(a["cs"] == b["cs"] and a["type"] == b["type"] == "COC", f"COC group {g}: ports not at the same CS")
        tier = "real_dir" if g in groups_real else ("md" if g in md_groups else "inf")
        groups.append(dict(group=g, ports=list(pair), cs=a["cs"], tier=tier))
    check(sorted(g["cs"] for g in groups) == sorted({d["cs"] for d in devs if d["type"] == "COC"}), "COC group CS set")
    M.update(rings=rings, devices=devs, other_devices=other, aic_cores=cores, coc_groups=groups, data_tier=data_tier,
             reserved=dict(real["reserved"] if real else md["reserved"]),
             links=real["rings"][0]["links"] if real else None,
             leaf=({k: v for k, v in real["rings"][0]["leaf"].items() if not k.endswith("_line")} if real
                   else dict(cc=md["leaf_cc"], cw=md["leaf_cw"])))
    return M


def crosscheck(M, md, real):
    """Compare the real top config (if any) with the md tables."""
    diffs = []
    if real is None:
        return diffs
    if real["ring_cnt"] != md["ring_cnt"] or real["hring_cnt"] != md["hring_cnt"]:
        diffs.append(f"ring_cnt/Hring_cnt real {real['ring_cnt']}/{real['hring_cnt']} vs md {md['ring_cnt']}/{md['hring_cnt']}")
    for r, v in real["rings"].items():
        if v["cs_num"] != md["cs_num"] or v["topology"] != md["topology"]:
            diffs.append(f"ring {r}: CS_NUM/Topology real {v['cs_num']}/{v['topology']} vs md {md['cs_num']}/{md['topology']}")
    mdd = {(typ, p, row["ring"], cs) for typ, rows in (("AIC", md["aic_rows"]), ("COC", md["coc_rows"])) for row in rows for p, cs in zip(row["ports"], row["cs"])}
    rld = {(d["type"], d["port"], d["ring"], d["cs"]) for d in M["devices"]}
    for x in sorted(mdd - rld):
        diffs.append(f"md has {x[0]} {hex(x[1])} ring{x[2]} cs{x[3]}, real config does not")
    for x in sorted(rld - mdd):
        diffs.append(f"real config has {x[0]} {hex(x[1])} ring{x[2]} cs{x[3]}, md does not")
    for g, pair in md["portIdGroup"].items():
        if real["portIdGroup"].get(g) != pair:
            diffs.append(f"portIdGroup {g}: real {real['portIdGroup'].get(g)} vs md {pair}")
    if real["reserved"] != md["reserved"]:
        diffs.append(f"reserved CS: real {real['reserved']} vs md {md['reserved']}")
    lk = real["rings"][0]["links"]
    lat = (min(l["latency"] for l in lk), max(l["latency"] for l in lk))
    if md["link_latency"] and lat != tuple(md["link_latency"]):
        diffs.append(f"link latency range: real {lat[0]}~{lat[1]} vs md {md['link_latency'][0]}~{md['link_latency'][1]}")
    w0 = sorted((l["src"], l["dst"]) for l in lk if l["weighted"] == 0)
    if w0 != sorted(md["weighted0_links"]) or any(l["weighted"] not in (0, 1) for l in lk):
        diffs.append(f"weighted_latency: real 0 on {w0}, values {sorted({l['weighted'] for l in lk})} vs md 0 on {md['weighted0_links']}, 1 elsewhere")
    if M["leaf"] != dict(cc=md["leaf_cc"], cw=md["leaf_cw"]):
        diffs.append(f"Dat leaf-tag CS: real {M['leaf']} vs md cc {md['leaf_cc']} cw {md['leaf_cw']}")
    for d in M["other_devices"]:
        diffs.append(f"real config has a non-AIC/COC device {d['type']} {hex(d['port'])} (not drawn on the top-die rings)")
    return diffs


# ----------------------------------------------------------------------------
# 3. geometry (two concentric racetracks sharing the along-lane coordinate)
# ----------------------------------------------------------------------------
P = 150.0           # CS pitch
EXT = 60.0          # straights extend this far past the extreme CS
T_GAP = 180.0       # twin gap: outer lane <-> inner lane (holds the two port glyphs + caption)
I_GAP = 120.0       # interior gap between the two inner straights
RO, RI = I_GAP / 2 + T_GAP, I_GAP / 2
NA, NB = 11, 10     # lane A = CS0..10 (left->right), lane B = CS11..20 (right->left)
CSH = 7.0           # CS square half size
G_OFF = 50.0        # glyph centre offset from its lane (inside the twin gap)
W_CANVAS = 2400


class Geo:
    def __init__(self, y_top_lane_outer):
        self.X0 = (W_CANVAS - (10 * P + 2 * (EXT + RO))) / 2 + RO + EXT
        self.Yc = y_top_lane_outer + RO
        self.x_l, self.x_r = self.X0 - EXT, self.X0 + 10 * P + EXT

    def cs_x(self, k):
        return self.X0 + k * P if k < NA else self.X0 + (NA - 1.5 - (k - NA)) * P

    @staticmethod
    def lane_of(k):
        return "A" if k < NA else "B"

    def lane_y(self, ring, lane):
        r = RO if ring == 0 else RI
        return self.Yc - r if lane == "A" else self.Yc + r

    def cs_xy(self, ring, k):
        return self.cs_x(k), self.lane_y(ring, self.lane_of(k))

    def glyph_y(self, ring, k):
        """glyph centre: inside the twin gap, ring0 near the outer lane, ring1 near the inner lane."""
        lane = self.lane_of(k)
        y = self.lane_y(ring, lane)
        return y + G_OFF if (ring == 0) == (lane == "A") else y - G_OFF


# ----------------------------------------------------------------------------
# 4. drawing helpers
# ----------------------------------------------------------------------------
def glyph_bbox(typ, x, y):
    return (x - 32, y - 20, x + 32, y + 20) if typ == "AIC" else (x - 24, y - 24, x + 24, y + 24)


def draw_glyph(svg, typ, x, y, col, extra=""):
    if typ == "AIC":
        return (f'<rect x="{f1(x - 32)}" y="{f1(y - 20)}" width="64" height="40" rx="9" fill="{col}" stroke="#ffffff" stroke-width="2"{extra}/>')
    return f'<circle cx="{f1(x)}" cy="{f1(y)}" r="24" fill="{col}" stroke="#ffffff" stroke-width="2"{extra}/>'


def tier_tag(svg, x, y, tier, fs=17):
    lab, col = TIER[tier]
    s = f"[{lab}]"
    svg.text("header", x, y, s, fs=fs, fill=col, weight="bold", kind="hdr")
    return tw(s, fs) + 8


def tier_lines(svg, x, y, items, fs=17, width=2300, step=25):
    """items: (tier, text). The tier tag is bold + coloured, the text wraps with a hanging indent."""
    for tier, txt in items:
        tagw = tier_tag(svg, x, y, tier, fs)
        first = True
        for ln in wrap_text(txt, fs, width - tagw):
            svg.text("header", x + tagw, y, ln, fs=fs, fill="#222", kind="hdr")
            y += step
            first = False
        if first:
            y += step
    return y


# ----------------------------------------------------------------------------
# 5. the figure
# ----------------------------------------------------------------------------
def build_figure(M, md, cob, links, bottom_nodes, real, diffs, out_dir):
    svg = Svg(W_CANVAS, 10)
    W = W_CANVAS
    devs = M["devices"]
    cores, groups, reserved = M["aic_cores"], M["coc_groups"], M["reserved"]
    dtier = M["data_tier"]
    real_mode = real is not None

    # ---------------- header
    svg.text("header", 40, 62, "顶die (Top die, 12 颗共用 parameter_AI_top) NoC 拓扑 — 来源 docs/noc_setup.md §3 (无真实 top die ring_cfg)"
             if not real_mode else f"顶die (Top die, 12 颗共用 parameter_AI_top) NoC 拓扑 — 来源 {real['rel']} (真实 parameter_AI_top/ring_cfg)",
             fs=34, weight="bold", fill="#111", kind="hdr")
    banner = ("注意: 仓库中没有 top die 的 manyring.csv / Network_parameter*.csv; 环/CS/挂载来自 md, 待用真实文件确认"
              if not real_mode else
              f"环 / CS / 设备挂载 / 链路延迟均取自真实 top die ring_cfg ({real['rel']}); 与 docs/noc_setup.md §3 比对: "
              + ("全部一致" if not diffs else f"{len(diffs)} 项差异 (见 Summary / JSON md_crosscheck)"))
    bcol = "#c92a2a" if not real_mode else ("#2b8a3e" if not diffs else "#d9480f")
    b_lines = wrap_text(banner, 22, W - 110)
    svg.rect("header", 30, 80, W - 60, 16 + 32 * len(b_lines), "#fff4e6" if bcol != "#2b8a3e" else "#ebfbee", bcol, 2.5)
    for i, bl in enumerate(b_lines):
        svg.text("header", 46, 111 + 32 * i, bl, fs=22, weight="bold", fill=bcol, kind="hdr")
    y = 160 + 32 * (len(b_lines) - 1)
    svg.text("header", 40, y, "Summary", fs=19, weight="bold", fill="#111", kind="hdr")
    y += 30
    cs_n = md["cs_num"]
    n_aic, n_coc = sum(d["type"] == "AIC" for d in devs), sum(d["type"] == "COC" for d in devs)
    ln = md["line"]
    summary = [
        ("md", f"Top die {len(TOP_DIES)} 颗 ({', '.join(map(str, TOP_DIES))}) 共用 parameter_AI_top; 每颗 {md['ring_cnt']} 个 HRing (ring0 / ring1), 无 VRing, 无 RBRG "
               f"[noc_setup.md §3.1, L{ln['ring_cnt']}-{ln['hring_cnt']}]"),
        ("md", f"两环拓扑完全一致: CS_NUM {cs_n} (CS0..{md['node_list_last']}), {md['topology']}; 链路延迟 {md['link_latency'][0]}~{md['link_latency'][1]}, "
               f"CS{md['weighted0_links'][0][0]}-{md['weighted0_links'][0][1]} / CS{md['weighted0_links'][1][0]}-{md['weighted0_links'][1][1]} / "
               f"CS{md['weighted0_links'][2][0]}-{md['weighted0_links'][2][1]} 的 weighted_latency = 0 [L{ln['cs_num']}, L{ln['weighted']}]"),
        ("md", f"设备 (全部 1x1, 全部 UP 口挂载 [L{ln['up']}]): {n_aic} 个 AIC 端口 (0x0..0x{md['ai_core_port_list'][1]:x}) + {n_coc} 个 COC 端口 (0x40..0x4f); "
               f"偶数端口挂 ring0, 奇数端口挂 ring1 [表 L{ln['aic_table']} / L{ln['coc_table']}]; AIC CS {','.join(map(str, sorted({c['cs'] for c in cores})))}, "
               f"COC CS {','.join(map(str, sorted({g['cs'] for g in groups})))}"),
        ("md", f"保留 CS: " + ", ".join(f"CS{cs} {nm}" for cs, nm in sorted(reserved.items())) + f" [L{ln['reserved']}]; Dat 静态 leaf-tag CS: cc "
               + " ".join(map(str, md["leaf_cc"])) + " / cw " + " ".join(map(str, md["leaf_cw"])) + f" [L{ln['leaf_cc']}-{ln['leaf_cw']}] (本图不画); "
               f"源码 TNetwork.cpp:165-181 在 AI_TOP_DIE 上为这些 CS 预留 COC 槽位"),
        ("real", "3DIO: bottom_daw.cfg 3Dio_link_connect 共 96 条 (bottom 0 idx i → top 1+i//8 io i%8; bottom 7 idx i → top 8+i//8 io i%8), "
                 "coalesceBufId = tgtIo, coalesceBufIoPortId = 0; 即每颗 top die 有 8 条 3DIO 链路 (link g = top io g)"),
        ("real", f"COB_Port_List: 每颗 top die 有 16 个 COC 端口 (die<<16 | 0x40..0x4f), {len(TOP_DIES)} 颗全部一致"),
        ("src", "3DIO 不是 top die 环上的设备: TMultiRing.cpp devTypeByPort 在 AI_TOP_DIE 上 port<0x40 → AIC, 0x40..0x7f → COC, 没有 3DIO 类型; noc_setup.md 7.2 也说 top die AIC/COC 无 ConnectDev 直连 3DIO"),
    ]
    if real_mode:
        rl, r0 = real["line"], real["rings"][0]
        lk = M["links"]
        dev_lines = sorted(d["src_line"] for d in devs)
        w0 = [f"CS{l['src']}→CS{l['dst']}" for l in lk if l["weighted"] == 0]
        summary[0:4] = [
            ("real_dir", f"Top die {len(TOP_DIES)} 颗 ({', '.join(map(str, TOP_DIES))}) 共用 parameter_AI_top; 每颗 ring_cnt {real['ring_cnt']} / Hring_cnt {real['hring_cnt']} "
                         f"(ring0 / ring1), 无 VRing, 无 ConnectPoint (无 RBRG) [manyring.csv L{rl['ring_cnt']}-{rl['hring_cnt']}]"),
            ("real_dir", f"两环拓扑完全一致: CS_NUM {cs_n} (CS0..{cs_n - 1}), {M['rings'][0]['topology']}, {len(lk)} 条 Link [{r0['file']} / Network_parameter1.csv]; "
                         f"latency (CS0→CS1 … CS20→CS0) = {' '.join(str(l['latency']) for l in lk)}, 一圈 {sum(l['latency'] for l in lk)} 周期; "
                         f"weighted_latency = 0 on {' / '.join(w0)}, 其余 1 (路由按跳数计)"),
            ("real_dir", f"设备 (全部 1x1, 4 通道同一挂点, 全部 UP 口, 无 DOWN 挂载): {n_aic} 个 AIC 端口 (0x0..0x{max(d['port'] for d in devs if d['type'] == 'AIC'):x}) + "
                         f"{n_coc} 个 COC 端口 (0x40..0x4f); 偶数端口挂 ring0, 奇数端口挂 ring1 [manyring.csv L{dev_lines[0]}-{dev_lines[-1]}]; "
                         f"AIC CS {','.join(map(str, sorted({c['cs'] for c in cores})))}, COC CS {','.join(map(str, sorted({g['cs'] for g in groups})))}; "
                         f"portIdGroup 0..7 = (0x40+2g, 0x41+2g) [L{rl['portIdGroup']}..]"),
            ("real_dir", f"保留 CS: " + ", ".join(f"CS{cs} {nm}" for cs, nm in sorted(reserved.items())) + f" [manyring.csv L{rl['reserved']} 注释, 无 ConnectDev]; "
                         f"Dat 静态 leaf-tag CS: cc {' '.join(map(str, M['leaf']['cc']))} / cw {' '.join(map(str, M['leaf']['cw']))} "
                         f"[Network_parameter0.csv_Dat L{r0['leaf']['cc_line']}-{r0['leaf']['cw_line']}] (本图不画); 源码 TNetwork.cpp:165-181 在 AI_TOP_DIE 上为这些 CS 预留 COC 槽位"),
            ("md", f"docs/noc_setup.md §3 与真实 ring_cfg 比对: " + ("环数 / CS_NUM / 拓扑 / 设备表 / portIdGroup / 保留 CS / 链路延迟范围 / weighted_latency / leaf-tag 全部一致"
                   if not diffs else "差异: " + "; ".join(diffs[:6]) + (" …" if len(diffs) > 6 else ""))),
        ]
    y = tier_lines(svg, 40, y, summary, 17, W - 80)
    y += 6
    svg.text("header", 40, y, "Provenance (证据分级)", fs=19, weight="bold", fill="#111", kind="hdr")
    y += 30
    conflicts = M["conflicts"]
    prov = [
        ("real", "docs/bottom_daw.cfg: COB_Port_List, 3Dio_link_connect (已解析并断言); bottom 3DIO 节点的 H/V 对与 CS 取自 docs/bottom_die_topology/bottom_die_topology_facts.json three_dio_nodes (bottom die 0; "
                 "bottom die 7 使用同一份 bottom_manyring.csv, 同一张 idx 表)"),
        ("src", "src/TMultiRing.cpp:712-720 devTypeByPort (top die: port<0x40 AIC, 0x40..0x7f COC); src/TNetwork.cpp:165-181 (Dat sta_leaf_tag_cc/cw CS 预留 COC 槽位)"),
        ("md", f"docs/noc_setup.md §3 (L{md['section'][0]}-{md['section'][1]}): 环数, CS_NUM, 拓扑, 设备表 (AIC {n_aic} / COC {n_coc} 端口 → CS), 保留 CS 注释, leaf-tag CS, portIdGroup 0/1/7, "
               f"ai_core_port_list 0x0..0x{md['ai_core_port_list'][1]:x}, port_cnt_per_aic {md['port_cnt_per_aic']} — md 内容, 非真实 cfg, 待用真实文件确认"),
        ("inf", f"AIC core k = 端口 2k (ring0) + 2k+1 (ring1), 在同一 CS (依据 port_cnt_per_aic {md['port_cnt_per_aic']} + 偶/奇端口分环 + 两环 CS 列表相同); 图中仍画成两个独立的 1x1 端口, 不合并 [†]"),
        ("inf", "COC portIdGroup g = (0x40+2g, 0x41+2g): md 只列出 group 0, 1, 7, group 2..6 按规律补全 [†]; 3DIO link g 落在 coalesce buf g [真实 cfg], 把它对应到 COC group g 是推断 "
                "(8 个 coalesce buffer ↔ 8 个 portIdGroup; md 3.3 说 portIdGroup 是 COC 分组) [†]"),
    ]
    if real_mode:
        prov[2:5] = [
            ("real_dir", f"{real['rel']}: manyring.csv (环数, 36 条 ConnectDev, 8 条 portIdGroup, 保留 CS 注释), Network_parameter0/1.csv (CS_NUM, Node_list, Topology, 21 条 Link 的 latency / weighted_latency), "
                         "Network_parameter0/1.csv_Dat (leaf-tag CS) — 已解析并断言两环一致; 该目录取自 TOP/top_Davinci/export_dv200_12top_2bot/parameter_AI_top/ring_cfg"),
            ("md", f"docs/noc_setup.md §3 (L{md['section'][0]}-{md['section'][1]}): 仅用于比对, 以及 ai_core_port_list 0x0..0x{md['ai_core_port_list'][1]:x}, "
                   f"port_cnt_per_aic {md['port_cnt_per_aic']} (出自 TopologyAndIDMap.cfg, 不在 ring_cfg 中)"),
            ("inf", f"AIC core k = 端口 2k (ring0) + 2k+1 (ring1), 在同一 CS (依据 port_cnt_per_aic {md['port_cnt_per_aic']} + 偶/奇端口分环 + 两环 CS 列表相同); 图中仍画成两个独立的 1x1 端口, 不合并 [†]"),
            ("inf", "3DIO link g 落在 coalesce buf g [真实 cfg]; 把 coalesce buf g 对应到 COC portIdGroup g [真实 top ring_cfg] 是推断 (8 个 coalesce buffer ↔ 8 个 portIdGroup) [†]"),
        ]
    for c in conflicts:
        prov.append(("conf", c))
    y = tier_lines(svg, 40, y, prov, 17, W - 80)
    y += 10

    # legend (horizontal flow)
    svg.text("header", 40, y, "Legend / 图例", fs=19, weight="bold", fill="#111", kind="hdr")
    y += 12
    leg_top = y
    lx, ly = 40.0, y + 26
    row_h = 38

    def leg_item(sample, label, w_sample=60):
        nonlocal lx, ly
        need = w_sample + 14 + tw(label, 15) + 30
        if lx + need > W - 40:
            lx, ly = 40.0, ly + row_h
        sample(lx, ly)
        svg.text("header", lx + w_sample + 10, ly + 5, label, fs=15, fill="#222", kind="hdr")
        lx += need

    def s_line(col):
        return lambda x, y_: svg.line("header", x, y_, x + 50, y_, col, 3.2)

    def s_cs(fill, stroke):
        return lambda x, y_: svg.rect("header", x + 20, y_ - CSH, 2 * CSH, 2 * CSH, fill, stroke, 1.8)

    def s_aic(x, y_):
        svg.add("header", draw_glyph(svg, "AIC", x + 28, y_, DEV_COL["AIC"]))

    def s_coc(x, y_):
        svg.add("header", draw_glyph(svg, "COC", x + 28, y_, DEV_COL["COC"]))

    def s_dio(x, y_):
        svg.add("header", f'<polygon points="{f1(x + 28)},{f1(y_ - 14)} {f1(x + 42)},{f1(y_)} {f1(x + 28)},{f1(y_ + 14)} {f1(x + 14)},{f1(y_)}" fill="{DIO_COL}" stroke="#fff" stroke-width="1.5"/>')

    def s_dot(x, y_):
        svg.line("header", x + 4, y_, x + 54, y_, DIO_COL, 1.6, 'stroke-dasharray="2 4"')

    def s_tag(x, y_):
        svg.rect("header", x, y_ - 12, 56, 24, "#e9ecef", "#868e96", 1.5, 'rx="4"')

    leg_item(s_line(RING_COL[0]), "ring0 = 外圈 (HRing, 蓝)")
    leg_item(s_line(RING_COL[1]), "ring1 = 内圈 (HRing, 橙)")
    leg_item(s_cs("#fff", RING_COL[0]), "CrossStation (2 环 × 21 = 42 个), 方块旁 CSn = 编号")
    leg_item(s_cs("#ced4da", "#495057"), "保留 CS (灰) [manyring.csv 注释]" if real_mode else "保留 CS (灰) [md 注释]")
    leg_item(s_aic, "AIC 端口 (1x1, UP)")
    leg_item(s_coc, "COC 端口 (1x1, UP)")
    leg_item(lambda x, y_: svg.line("header", x, y_, x + 50, y_, "#444", 2), "实线 stub = UP 挂载 (虚线 = DOWN)")
    leg_item(s_dio, "3DIO link g (不是环上设备)")
    leg_item(s_dot, "虚线引线 = 指向 COC group g 所在 CS (推断)")
    leg_item(s_tag, "保留 CS 标注")
    if real_mode:
        leg_item(lambda x, y_: svg.text("header", x + 4, y_ + 6, "2 / 3*", fs=16, weight="bold", fill=LINK_COL, kind="hdr"),
                 "灰色数字 (ring0 直道内侧 / 两端弧外) = 两个 CS 之间的链路 latency (周期, 两环相同); * = weighted_latency 0 (其余为 1)", w_sample=70)
    ly += 34
    for s in (
        "端口 id 写在图元内; 每个端口是一个独立节点: 同一 CS 的 ring0 端口 (靠外圈) 与 ring1 端口 (靠内圈) 叠放在双环之间; 双环之间的小字: AIC core k† = 端口 2k + 2k+1 (推断), COC grp g = portIdGroup g "
        + ("(manyring.csv 列出 g = 0..7)." if real_mode else "(md 列出 g = 0, 1, 7; 其余 †)."),
        "lane A = 上直道 CS0..10 自左向右 (CW = 编号 +1), 右弧 = 链路 CS10→CS11; lane B = 下直道 CS11..20 自右向左, 左弧 = wrap 链路 CS20→CS0; lane B 的 CS 错开半个 pitch (CS11 在 CS9 与 CS10 之间, …, CS20 在 CS0 与 CS1 之间); 两环同号 CS 上下对齐.",
        "3DIO 不是 top die 环上的设备 (源码 devTypeByPort 无 3DIO; noc_setup.md 7.2); link g → coalesce buf g [真实 cfg daw.cfg] = COC portIdGroup g [推断]. 菱形标注: link g, 对端 bottom idx 8·k+g (top die 的序号 k: die 1..6 → bottom 0, die 8..13 → bottom 7), buf g · COC 端口.",
        ("证据分级标签: [真实 top ring_cfg] docs/top_ring_cfg/ring_cfg; [真实 cfg] bottom_daw.cfg; [源码] src/*.cpp; [md 未确认] noc_setup.md §3 (仅比对); [推断] 推理; [md 冲突/错误] md 间/源码间矛盾; † = 推断项."
         if real_mode else
         "证据分级标签: [真实 cfg] bottom_daw.cfg; [源码] src/*.cpp; [md 未确认] noc_setup.md §3 (非真实配置); [推断] 推理; [md 冲突/错误] md 间/源码间矛盾; † = 推断项."),
    ):
        for l2 in wrap_text(s, 15, W - 80):
            svg.text("header", 40, ly, l2, fs=15, fill="#222", kind="hdr")
            ly += 21
    leg_bottom = ly + 6
    svg.rect("header", 26, leg_top - 22, W - 52, leg_bottom - (leg_top - 22), "none", "#9aa5b1", 1.2)
    hdr_end = leg_bottom + 30
    svg.rect("hdrbg", 0, 0, W, hdr_end - 10, "#f6f8fb", "none")

    # ---------------- main drawing
    top_margin = 250.0                      # above the outer top lane: dio labels, tags, cs labels
    geo = Geo(hdr_end + top_margin)
    Yc, x_l, x_r = geo.Yc, geo.x_l, geo.x_r
    lanes, arcs = [], []
    for ring in (0, 1):
        R = RO if ring == 0 else RI
        col = RING_COL[ring]
        tier = "outer" if ring == 0 else "inner"
        for lane in "AB":
            yy = geo.lane_y(ring, lane)
            lanes.append((ring, lane, yy))
            svg.add("lanes", f'<line data-kind="lane" data-ring="{ring}" data-lane="{lane}" data-tier="{tier}" data-cs-dir="{"+x" if lane == "A" else "-x"}" '
                             f'x1="{f1(x_l)}" y1="{f1(yy)}" x2="{f1(x_r)}" y2="{f1(yy)}" stroke="{col}" stroke-width="3.2"/>')
        for end, cx in (("wrap", x_l), ("fold", x_r)):
            if end == "wrap":
                d_ = f"M {f1(cx)},{f1(Yc + R)} A {f1(R)},{f1(R)} 0 0 1 {f1(cx)},{f1(Yc - R)}"
            else:
                d_ = f"M {f1(cx)},{f1(Yc - R)} A {f1(R)},{f1(R)} 0 0 1 {f1(cx)},{f1(Yc + R)}"
            arcs.append((ring, end, cx, Yc, R))
            svg.add("lanes", f'<path data-kind="arc" data-ring="{ring}" data-end="{end}" data-cx="{f1(cx)}" data-cy="{f1(Yc)}" data-r="{f1(R)}" d="{d_}" '
                             f'fill="none" stroke="{col}" stroke-width="3.2"/>')

    # CS squares + labels
    cs_box = {}
    for ring in (0, 1):
        for k in range(21):
            x, y_ = geo.cs_xy(ring, k)
            cs_box[(ring, k)] = (x - CSH, y_ - CSH, x + CSH, y_ + CSH)
            is_res = k in reserved
            svg.reg("cs", f"{ring}:{k}", cs_box[(ring, k)])
            svg.add("cs", f'<g data-kind="cs" data-ring="{ring}" data-cs="{k}" data-cx="{f1(x)}" data-cy="{f1(y_)}" data-lane="{geo.lane_of(k)}">'
                          f'<rect x="{f1(x - CSH)}" y="{f1(y_ - CSH)}" width="{f1(2 * CSH)}" height="{f1(2 * CSH)}" fill="{"#ced4da" if is_res else "#ffffff"}" '
                          f'stroke="{"#495057" if is_res else RING_COL[ring]}" stroke-width="2"/></g>')
            lane = geo.lane_of(k)
            if ring == 0:
                ty = y_ - 12 if lane == "A" else y_ + 30
            else:
                ty = y_ + 30 if lane == "A" else y_ - 12
            svg.text("labels", x + 12, ty, f"CS{k}", fs=17, fill=RING_COL[ring], weight="bold", kind="cslabel", key=f"{ring}:{k}",
                     extra=f'data-kind="cslabel" data-ref="{ring}:{k}" data-x="{f1(x + 12)}" data-y="{f1(ty)}"')

    # link latency (identical on both rings): inside the twin gap next to the ring0 lane, midway between the two CS
    for l in M["links"] or []:
        a, b = l["src"], l["dst"]
        la, lb = geo.lane_of(a), geo.lane_of(b)
        if la == lb:
            x, yy, anchor = (geo.cs_x(a) + geo.cs_x(b)) / 2, geo.lane_y(0, la), "middle"
            ty = yy + 24 if la == "A" else yy - 10
        elif la == "A":
            x, ty, anchor = x_r + RO + 12, Yc + 6, "start"
        else:
            x, ty, anchor = x_l - RO - 12, Yc + 6, "end"
        svg.text("labels", x, ty, f"{l['latency']}{'*' if l['weighted'] == 0 else ''}", fs=16, anchor=anchor, fill=LINK_COL, weight="bold",
                 kind="linklabel", key=f"{a}-{b}",
                 extra=f'data-kind="link" data-src="{a}" data-dst="{b}" data-latency="{l["latency"]}" data-weighted="{l["weighted"]}" data-tier="real_dir"')

    # devices
    glyph_bb = {}
    for d in sorted(devs, key=lambda d: d["port"]):
        ring, k, typ = d["ring"], d["cs"], d["type"]
        cx, cy = geo.cs_xy(ring, k)
        gx, gy = cx, geo.glyph_y(ring, k)
        port = f"0x{d['port']:x}"
        bb = glyph_bbox(typ, gx, gy)
        glyph_bb[port] = bb
        svg.reg("dev", port, bb)
        dash = ' stroke-dasharray="6 4"' if d["side"] == "DOWN" else ""
        svg.add("stubs", f'<line data-kind="stub" data-owner="{port}" data-ring="{ring}" data-cs="{k}" data-side="{d["side"]}" '
                         f'x1="{f1(gx)}" y1="{f1(gy)}" x2="{f1(cx)}" y2="{f1(cy)}" stroke="#444" stroke-width="2.4"{dash}/>')
        svg.add("devs", f'<g data-kind="dev" data-type="{typ}" data-port="{port}" data-ring="{ring}" data-cs="{k}" data-side="{d["side"]}" '
                        f'data-cx="{f1(gx)}" data-cy="{f1(gy)}" data-tier="{d["tier"]}">{draw_glyph(svg, typ, gx, gy, DEV_COL[typ])}</g>')
        svg.text("labels", gx, gy + 6, port, fs=17, anchor="middle", fill="#fff", weight="bold", kind="devlabel", key=port,
                 extra=f'data-kind="devlabel" data-ref="{port}" data-x="{f1(gx)}" data-y="{f1(gy + 6)}"')
        d["cx"], d["cy"], d["gx"], d["gy"] = cx, cy, gx, gy
    # pair captions in the middle of the twin gap
    for c in cores:
        k = c["cs"]
        x = geo.cs_x(k)
        lane = geo.lane_of(k)
        mid = (geo.lane_y(0, lane) + geo.lane_y(1, lane)) / 2
        svg.text("labels", x, mid + 6, f"AIC core {c['core']}†", fs=15, anchor="middle", fill="#0b7285", kind="paircap", key=f"aic{c['core']}",
                 extra=f'data-kind="paircap" data-ref="aic{c["core"]}" data-tier="inf"')
    for g in groups:
        k = g["cs"]
        x = geo.cs_x(k)
        lane = geo.lane_of(k)
        mid = (geo.lane_y(0, lane) + geo.lane_y(1, lane)) / 2
        mark = "" if g["tier"] in ("md", "real_dir") else "†"
        svg.text("labels", x, mid + 6, f"COC grp {g['group']}{mark}", fs=15, anchor="middle", fill="#2b8a3e", kind="paircap", key=f"coc{g['group']}",
                 extra=f'data-kind="paircap" data-ref="coc{g["group"]}" data-tier="{g["tier"]}"')

    # reserved CS tags (outside the outer lane)
    for cs, name in sorted(reserved.items()):
        x, y_ = geo.cs_xy(0, cs)
        lane = geo.lane_of(cs)
        ty = y_ - 56 if lane == "A" else y_ + 56
        bb = (x - 42, ty - 14, x + 42, ty + 14)
        svg.reg("tag", name, bb)
        svg.add("tags", f'<g data-kind="reserved" data-ring="0,1" data-cs="{cs}" data-name="{name}" data-tier="{"real_dir" if real_mode else "md"}">'
                        f'<rect x="{f1(x - 42)}" y="{f1(ty - 14)}" width="84" height="28" rx="5" fill="#e9ecef" stroke="#868e96" stroke-width="1.6"/>'
                        f'<text x="{f1(x)}" y="{f1(ty + 6)}" font-size="17" font-weight="bold" text-anchor="middle" fill="#343a40">{name}</text></g>')
        svg.line("tags", x, y_ - 9 if lane == "A" else y_ + 9, x, ty + (14 if lane == "A" else -14), "#868e96", 1.4, 'stroke-dasharray="3 3"')

    # 3DIO link markers
    dio_bb = {}
    for g in groups:
        k, gi = g["cs"], g["group"]
        x, y_ = geo.cs_xy(0, k)
        lane = geo.lane_of(k)
        dy = -112 if lane == "A" else 112
        cy = y_ + dy
        bb = (x - 17, cy - 17, x + 17, cy + 17)
        dio_bb[gi] = bb
        svg.reg("dio", gi, bb)
        ports = f"0x{g['ports'][0]:x},0x{g['ports'][1]:x}"
        svg.add("dio", f'<g data-kind="dio-link" data-g="{gi}" data-cs="{k}" data-coc="{ports}" data-tier="inf">'
                       f'<polygon points="{f1(x)},{f1(cy - 17)} {f1(x + 17)},{f1(cy)} {f1(x)},{f1(cy + 17)} {f1(x - 17)},{f1(cy)}" fill="{DIO_COL}" stroke="#fff" stroke-width="2"/></g>')
        # dotted leader up to the outer CS square (does not cross any lane)
        svg.line("dio", x, cy + (17 if lane == "A" else -17), x, y_ + (-CSH if lane == "A" else CSH), DIO_COL, 1.6, 'stroke-dasharray="2 4"')
        lines = [f"3DIO link {gi}", "⇐ bottom idx 8·k+" + str(gi), f"→ buf {gi} = COC 0x{g['ports'][0]:x}|0x{g['ports'][1]:x}†"]
        for i, t in enumerate(lines):
            ty = (cy - 24 - (len(lines) - 1 - i) * 18) if lane == "A" else (cy + 38 + i * 18)
            svg.text("labels", x, ty, t, fs=15, anchor="middle", fill="#5f2a7a", weight="bold" if i == 0 else "normal", kind="diolabel", key=f"{gi}.{i}")

    # ring name tags in the interior
    svg.text("labels", geo.X0 + 5 * P - 20, Yc - 2, "ring0 = 外圈 (蓝)", fs=18, anchor="end", fill=RING_COL[0], weight="bold", kind="ringname", key="r0")
    svg.text("labels", geo.X0 + 5 * P + 20, Yc - 2, "ring1 = 内圈 (橙)", fs=18, anchor="start", fill=RING_COL[1], weight="bold", kind="ringname", key="r1")
    svg.text("labels", geo.X0 + 5 * P, Yc + 22, "每环 21 CS · FullRing · 双向 · 12 颗 top die 共用", fs=16, anchor="middle", fill="#555", kind="ringname", key="r2")

    # ---------------- 3DIO link table
    y0 = geo.Yc + RO + 250
    svg.text("panel", 40, y0, "3DIO 链路表 (bottom_daw.cfg 3Dio_link_connect, 真实)", fs=28, weight="bold", fill="#111", kind="ptitle")
    y0 += 14
    svg.text("panel", 40, y0 + 22, "行 = top die, 列 = link g (= top io g = coalesce buf g); 格内: b<bottom die> #<3DIO idx>, 下行: bottom 侧 H 对·CS / V 对·CS (来自 bottom_die_topology_facts.json three_dio_nodes; "
             "bottom 7 与 bottom 0 共用 bottom_manyring.csv, 同一张 idx 表)", fs=15, fill="#444", kind="ptitle", key="ptitle2")
    y0 += 40
    LBLW, CW_, CH_, HH_ = 150.0, 270.0, 66.0, 60.0
    tx0 = (W - (LBLW + 8 * CW_)) / 2
    check(tx0 >= 20, "3DIO table too wide for the canvas")
    # column headers
    gtier = {g["group"]: g for g in groups}
    for g in range(8):
        x = tx0 + LBLW + g * CW_
        svg.rect("panel", x, y0, CW_, HH_, "#e8ecf2", "#9aa5b1", 1)
        grp = gtier[g]
        svg.text("panel", x + CW_ / 2, y0 + 24, f"link g={g} · buf {g}", fs=17, anchor="middle", weight="bold", fill="#222", kind="cell")
        mark = "" if grp["tier"] in ("md", "real_dir") else "†"
        svg.text("panel", x + CW_ / 2, y0 + 47, f"COC 0x{grp['ports'][0]:x}|0x{grp['ports'][1]:x}{mark} · CS{grp['cs']}", fs=15, anchor="middle", fill="#2b8a3e", kind="cell")
    svg.rect("panel", tx0, y0, LBLW, HH_, "#e8ecf2", "#9aa5b1", 1)
    svg.text("panel", tx0 + LBLW / 2, y0 + 36, "top die", fs=17, anchor="middle", weight="bold", kind="cell")
    link_of = {(l["top_die"], l["top_io"]): l for l in links}
    cells = 0
    for r, T in enumerate(TOP_DIES):
        yy = y0 + HH_ + r * CH_
        svg.rect("panel", tx0, yy, LBLW, CH_, "#f1f3f5", "#9aa5b1", 1)
        svg.text("panel", tx0 + LBLW / 2, yy + 28, f"top die {T}", fs=18, anchor="middle", weight="bold", kind="cell")
        b_ = link_of[(T, 0)]["bottom_die"]
        svg.text("panel", tx0 + LBLW / 2, yy + 52, f"⇐ bottom {b_}", fs=15, anchor="middle", fill="#555", kind="cell")
        for g in range(8):
            l = link_of[(T, g)]
            nb = bottom_nodes[l["bottom_idx"]]
            x = tx0 + LBLW + g * CW_
            hs = f"H{nb['h_rings'][0]}/{nb['h_rings'][1]}·cs{nb['h_cs']}"
            vs = f"V{nb['v_rings'][0]}/{nb['v_rings'][1]}·cs{nb['v_cs']}"
            svg.add("panel", f'<g data-kind="dio-cell" data-top="{T}" data-g="{g}" data-bottom="{l["bottom_die"]}" data-idx="{l["bottom_idx"]}" '
                             f'data-coalesce="{l["coalesce_buf"]}" data-tier="real">'
                             f'<rect x="{f1(x)}" y="{f1(yy)}" width="{f1(CW_)}" height="{f1(CH_)}" fill="#f3e9f8" stroke="#8e44ad" stroke-width="1"/></g>')
            svg.text("panel", x + CW_ / 2, yy + 26, f"b{l['bottom_die']} #{l['bottom_idx']}", fs=19, anchor="middle", weight="bold", fill="#4a1b66", kind="cell")
            svg.text("panel", x + CW_ / 2, yy + 51, f"{hs} {vs}", fs=15, anchor="middle", fill="#333", kind="cell")
            check(tw(f"{hs} {vs}", 15) < CW_ - 10, "dio-cell text too wide")
            cells += 1
    y_end = y0 + HH_ + len(TOP_DIES) * CH_
    note = ("3DIO 链路不是 top die 环上的设备: 链路 g 终止在 top die 的 coalesce buffer g [真实 cfg]; 把 coalesce buf g 对应到 COC portIdGroup g (COC 0x40+2g | 0x41+2g) 是推断 [†]. "
            "bottom 7 的 idx 表与 bottom 0 相同 (同一个 bottom_manyring.csv).")
    ny = y_end + 34
    for l2 in wrap_text(note, 16, W - 80):
        svg.text("panel", 40, ny, l2, fs=16, fill="#444", kind="note")
        ny += 24
    H_total = int(math.ceil(ny + 40))
    svg.H = H_total
    svg.rect("bg", 0, 0, W, H_total, "#ffffff")

    # ---------------- self-checks
    log = []
    kinds = collections.Counter(k for k, _, _ in svg.items)
    svg_text_probe = "\n".join(sum((v for v in svg.layers.values()), []))
    n = lambda kind: len(re.findall(rf'data-kind="{kind}"', svg_text_probe))
    expect = dict(lane=4, arc=4, cs=42, dev=36, stub=36, reserved=3, **{"dio-link": 8, "dio-cell": 96, "cslabel": 42, "devlabel": 36})
    expect["link"] = len(M["links"] or [])
    for kind, want in expect.items():
        check(n(kind) == want, f"drawn {kind}: {n(kind)} != {want}")
    check(sum(1 for d in devs if d["type"] == "AIC") == 20 and sum(1 for d in devs if d["type"] == "COC") == 16, "AIC/COC counts")
    # (1) stubs: start at the owner node, end at the CS centre, cross no lane
    lane_y_set = [(ring, lane, yy) for ring, lane, yy in lanes]
    for d in devs:
        check(abs(d["gx"] - d["cx"]) < 1e-9 and abs(d["gy"] - d["cy"]) > 20, f"stub of {d['port']} not a short vertical")
        y1, y2 = sorted((d["gy"], d["cy"]))
        for ring, lane, yy in lane_y_set:
            on_own = abs(yy - d["cy"]) < 1e-6 and ring == d["ring"]
            check(on_own or not (y1 + 1e-6 < yy < y2 - 1e-6), f"stub of port 0x{d['port']:x} crosses lane ring{ring}{lane}")
    # (2) nothing overlaps (CS squares, glyphs, tags, diamonds, every text)
    items = svg.items
    own_pairs = {("dev", "devlabel")}
    for i in range(len(items)):
        ki, yi, bi = items[i]
        for j in range(i + 1, len(items)):
            kj, yj, bj = items[j]
            if {ki, kj} == {"dev", "devlabel"} and yi == yj:
                continue
            check(not overlap(bi, bj, 0.5), f"overlap: {ki} {yi!r} {tuple(round(v) for v in bi)} / {kj} {yj!r} {tuple(round(v) for v in bj)}")
    # (3) no node / label on a lane line or arc
    segs = [((x_l, yy), (x_r, yy)) for _, _, yy in lane_y_set]
    arc_pts = []
    for ring, end, cx, cy, R in arcs:
        for i in range(61):
            phi = math.pi * i / 60
            arc_pts.append((cx - R * math.sin(phi) if end == "wrap" else cx + R * math.sin(phi), cy + R * math.cos(phi)))
    for kind, key, bb in items:
        if kind in ("cs", "hdr", "cell", "ptitle", "note"):
            continue
        for (a, b) in segs:
            check(not (bb[0] < b[0] and bb[2] > a[0] and bb[1] - 1.6 < a[1] < bb[3] + 1.6), f"{kind} {key!r} sits on a lane")
        for (px, py) in arc_pts:
            check(not (bb[0] - 1.6 < px < bb[2] + 1.6 and bb[1] - 1.6 < py < bb[3] + 1.6), f"{kind} {key!r} sits on an arc")
    # (4) labels are nearest to their own element
    for ring in (0, 1):
        for k in range(21):
            lb = [bb for kd, ky, bb in items if kd == "cslabel" and ky == f"{ring}:{k}"][0]
            ds = sorted((rdist(lb, bb), key) for key, bb in cs_box.items())
            check(ds[0][1] == (ring, k) and ds[0][0] < ds[1][0] - 1.0, f"cslabel {ring}:{k} nearer to CS {ds[0][1]} than to its own")
    for port, bb in glyph_bb.items():
        lb = [b for kd, ky, b in items if kd == "devlabel" and ky == port][0]
        check(bb[0] <= lb[0] and lb[2] <= bb[2] and bb[1] <= lb[1] and lb[3] <= bb[3], f"devlabel {port} not inside its glyph")
        others = [p for p, b2 in glyph_bb.items() if p != port and overlap(lb, b2)]
        check(not others, f"devlabel {port} overlaps glyph {others}")
    for g in range(8):
        for i in range(3):
            lb = [b for kd, ky, b in items if kd == "diolabel" and ky == f"{g}.{i}"][0]
            ds = sorted((rdist(lb, bb), gg) for gg, bb in dio_bb.items())
            check(ds[0][1] == g, f"3DIO label {g}.{i} nearer to marker {ds[0][1]}")
    for c in cores + groups:
        key = f"aic{c['core']}" if "core" in c else f"coc{c['group']}"
        lb = [b for kd, ky, b in items if kd == "paircap" and ky == key][0]
        own = [glyph_bb[f"0x{p:x}"] for p in c["ports"]]
        ds = sorted((rdist(lb, bb), p) for p, bb in glyph_bb.items())
        check({ds[0][1], ds[1][1]} == {f"0x{p:x}" for p in c["ports"]}, f"pair caption {key} not nearest to its own two glyphs")
    # (5) everything inside the canvas
    for kind, key, bb in items:
        check(bb[0] >= 0 and bb[1] >= 0 and bb[2] <= W and bb[3] <= H_total, f"{kind} {key!r} outside the canvas {bb}")
    check(sum(1 for r in (0, 1) for ring, lane, yy in lanes if ring == r) == 4, "lanes")
    log.append(f"canvas {W}x{H_total}; drawn: 2 rings (4 lanes + 4 arcs), 42 CS, 20 AIC + 16 COC ports with 36 stubs (0 lane crossings), 3 reserved CS, 8 dio-link markers, 96 dio-cells")
    log.append(f"self-checks: {len(items)} registered objects/texts, no overlaps, nothing on a lane/arc, every label nearest to its own element, all inside the canvas")
    drawn = dict(rings=2, lanes=4, arcs=4, cs=42, aic_ports=20, coc_ports=16, stubs=36, reserved=3, dio_links=8, dio_cells=cells,
                 cs_labels=42, dev_labels=36, link_latency_labels=len(M["links"] or []))
    order = ["bg", "hdrbg", "lanes", "stubs", "cs", "tags", "dio", "devs", "labels", "header", "panel"]
    return svg.render(order), drawn, dict(canvas=(W, H_total), log=log, geo=geo, header_end=hdr_end)


# ----------------------------------------------------------------------------
# 6. facts json
# ----------------------------------------------------------------------------
def build_json(M, md, cob, links, bottom_nodes, drawn, diffs, real):
    tier_name = {k: v[0] for k, v in TIER.items()}
    rings = [dict(id=r["id"], type="H", cs_num=r["cs_num"], topology=r["topology"], bidirectional=r["topology"] == "FullRing",
                  tier=tier_name[r["tier"]], source=(f"{real['rel']}/Network_parameter{r['id']}.csv" if real else f"{md['file']} L{md['line']['cs_num']}"))
             for r in M["rings"].values()]
    if real:
        for r in rings:
            r["links"] = [dict(src=l["src"], dst=l["dst"], latency=l["latency"], weighted_latency=l["weighted"], line=l["line"])
                          for l in real["rings"][r["id"]]["links"]]
            r["ring_latency"] = sum(l["latency"] for l in r["links"])
    devs = [dict(type=d["type"], port=f"0x{d['port']:x}", ring=d["ring"], cs=d["cs"], side=d["side"], tier=tier_name[d["tier"]],
                 source=(f"{md['file']} L{d['src_line']}" if not real else f"{real['rel']}/manyring.csv L{d['src_line']}"))
            for d in sorted(M["devices"], key=lambda d: d["port"])]
    dio = []
    for l in links:
        nb = bottom_nodes[l["bottom_idx"]]
        dio.append(dict(bottom_die=l["bottom_die"], bottom_idx=l["bottom_idx"], top_die=l["top_die"], top_io=l["top_io"], coalesce_buf=l["coalesce_buf"],
                        coalesce_port=l["coalesce_port"], daw_cfg_line=l["line"], tier=tier_name["real"],
                        bottom_h_port=nb["h_port"], bottom_h_rings=nb["h_rings"], bottom_h_cs=nb["h_cs"],
                        bottom_v_port=nb["v_port"], bottom_v_rings=nb["v_rings"], bottom_v_cs=nb["v_cs"],
                        bottom_idx_table="bottom_manyring.csv (bottom die 0; bottom die 7 uses the same table)" if l["bottom_die"] == 7 else "bottom_manyring.csv"))
    prov = {
        "real": ["docs/bottom_daw.cfg COB_Port_List: 16 COC ports 0x40..0x4f for each of the 12 top dies (parsed + asserted)",
                 "docs/bottom_daw.cfg 3Dio_link_connect: 96 lines, bottom 0 idx i -> top 1+i//8 io i%8, bottom 7 idx i -> top 8+i//8 io i%8, coalesceBufId == tgtIo, coalesceBufIoPortId == 0 (parsed + asserted)",
                 "bottom 3DIO idx -> (H pair, CS) / (V pair, CS): docs/bottom_die_topology/bottom_die_topology_facts.json three_dio_nodes"]
        + ([f"{real['rel']}: manyring.csv + Network_parameter*.csv (drawn as the data tier)"] if real else []),
        "source": ["src/TMultiRing.cpp:712-720 devTypeByPort: AI_TOP_DIE port<0x40 -> AIC, 0x40..0x7f -> COC (no 3DIO type on the top die)",
                   "src/TNetwork.cpp:165-181: on AI_TOP_DIE the Dat sta_leaf_tag_cc_cs / _cw_cs CS get reserved COC slots"],
        ("md_crosschecked" if real else "md_unconfirmed"): [
            f"docs/noc_setup.md section 3 (L{md['section'][0]}-{md['section'][1]}): ring_cnt/Hring_cnt, CS_NUM, Node_list, Topology, weighted_latency links, "
            "AIC/COC device tables, reserved-CS comment, Dat leaf-tag CS, portIdGroup, ai_core_port_list, port_cnt_per_aic -- "
            + ("cross-checked against the real ring_cfg (see md_crosscheck); ai_core_port_list / port_cnt_per_aic come from TopologyAndIDMap.cfg, which is not in ring_cfg"
               if real else "md content, NOT a real ring config")],
        "inferred": ["AIC core k = ports 2k (ring0) + 2k+1 (ring1) at the same CS (port_cnt_per_aic 2 + even/odd ring split + identical CS lists); drawn as two separate 1x1 ports"]
                    + ([] if real else ["COC portIdGroup g = (0x40+2g, 0x41+2g): md lists only groups 0, 1, 7; groups 2..6 completed by the pattern"])
                    + ["3DIO link g -> coalesce buf g [real] -> COC portIdGroup g (8 coalesce buffers <-> 8 portIdGroups)",
                       "the figure is generic: all 12 top dies share parameter_AI_top (noc_setup.md 1/3)"],
        "md_conflicts": M["conflicts"],
    }
    md_tables = dict(file=md["file"], section_lines=list(md["section"]), line=md["line"], ring_cnt=md["ring_cnt"], hring_cnt=md["hring_cnt"], cs_num=md["cs_num"],
                     node_list_last=md["node_list_last"], topology=md["topology"], link_latency=md["link_latency"], weighted0_links=md["weighted0_links"],
                     leaf_cc=md["leaf_cc"], leaf_cw=md["leaf_cw"], reserved={str(k): v for k, v in md["reserved"].items()},
                     aic_count_md=md.get("aic_count_md"), coc_count_md=md.get("coc_count_md"),
                     aic_rows=[dict(line=r["line"], ports=[hex(p) for p in r["ports"]], ring=r["ring"], cs=r["cs"]) for r in md["aic_rows"]],
                     coc_rows=[dict(line=r["line"], ports=[hex(p) for p in r["ports"]], ring=r["ring"], cs=r["cs"]) for r in md["coc_rows"]],
                     portIdGroup_in_md={str(g): [hex(p) for p in v] for g, v in md["portIdGroup"].items()},
                     ai_core_port_list=[hex(p) for p in md["ai_core_port_list"]], port_cnt_per_aic=md["port_cnt_per_aic"])
    return {
        "tier_legend": tier_name,
        "top_dies": TOP_DIES,
        "data_source": f"real {real['rel']}" if real else "docs/noc_setup.md section 3 (md, unconfirmed)",
        "rings": rings,
        "devices": devs,
        "reserved": [dict(cs=cs, name=nm, tier=tier_name["real_dir" if real else "md"]) for cs, nm in sorted(M["reserved"].items())],
        "dat_leaf_tag_cs": dict(cc=M["leaf"]["cc"], cw=M["leaf"]["cw"], tier=tier_name["real_dir" if real else "md"], not_drawn=True),
        "aic_cores": [dict(core=c["core"], ports=[f"0x{p:x}" for p in c["ports"]], cs=c["cs"], tier=tier_name["inf"]) for c in M["aic_cores"]],
        "coc_groups": [dict(group=g["group"], ports=[f"0x{p:x}" for p in g["ports"]], cs=g["cs"],
                            tier=(tier_name["md"] if g["tier"] == "md" else tier_name["real_dir"] if g["tier"] == "real_dir" else tier_name["inf"] + " (pattern completion)"),
                            dio_link=g["group"], dio_link_to_group_tier=tier_name["inf"]) for g in M["coc_groups"]],
        "cob_port_list": {str(d): [f"0x{p:x}" for p in sorted(v)] for d, v in sorted(cob.items())},
        "dio_links": dio,
        "md_tables": md_tables,
        "md_crosscheck": dict(performed=real is not None, differences=diffs),
        "other_devices_not_drawn": [dict(type=d["type"], port=f"0x{d['port']:x}", attach=d["attach"]) for d in M["other_devices"]],
        "provenance": prov,
        "drawn_counts": drawn,
    }


def collect_conflicts(md, real=None):
    cs_set = [i for i in range(32) if (0x55555 >> i) & 1]
    check(cs_set == list(range(0, 19, 2)), f"0x55555 bits {cs_set}")
    c = []
    l1 = find_line(DOCS / "topology.md", r"24 AI processing cores")
    l2 = find_line(DOCS / "topology.md", r"3Dio_daw_entry \(8, 0x50")
    l3 = find_line(DOCS / "flowcontrol_setup.md", r"flowCtrl_Static_CS.*0x55555.*偶数 CS")
    n_aic = sum(len(r["ports"]) for r in md["aic_rows"])
    src = f"the real top manyring.csv ({real['rel']})" if real else f"noc_setup.md 3.3 (L{md['line']['aic_count']})"
    c.append(f"topology.md L{l1} (2.1) says '24 AI cores', but {src} attaches {n_aic} AIC ports; noc_setup.md 3.4 (L{md['line']['ai_core_port_list']}) "
             f"gives {md.get('aic_count_md')} AIC x port_cnt_per_aic {md['port_cnt_per_aic']}" if l1 else "topology.md: AIC count line not found")
    c.append(f"topology.md L{l2} (2.3) gives the top 3Dio_daw_entry as 0x50..0x57, which lies in the COC port range 0x40..0x7f of devTypeByPort (TMultiRing.cpp:712-720), and noc_setup.md 7.2 says the top AIC/COC have no ConnectDev to 3DIO; "
             + (f"the real top manyring.csv has no ConnectDev for 0x50..0x57 either; " if real else "")
             + "no 3DIO device is drawn on the top-die rings (tests/soc_sim/gen_config.py hangs 0x50-0x57 DOWN on AIC CS only to satisfy its harness - test inference, not drawn)")
    if l3:
        c.append(f"flowcontrol_setup.md L{l3} (6.1) says flowCtrl_Static_CS 0x55555 = CS {{0,2,...,20}}, but 0x55555 has bits {cs_set[0]},{cs_set[1]},...,{cs_set[-1]} only (CS20 is not set)")
    return c


def png(svg_path):
    out = svg_path.with_suffix(".png")
    subprocess.run(["rsvg-convert", "-o", str(out), str(svg_path)], check=True)
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description="Generate the top-die NoC topology figure (+ facts JSON).")
    ap.add_argument("--top-cfg", default=None,
                    help="directory with a real top-die manyring.csv + Network_parameter<N>.csv (default: docs/top_ring_cfg/ring_cfg, used only if it exists)")
    ap.add_argument("--out", default=str(HERE), help="output directory (default: this script's directory)")
    args = ap.parse_args(argv)
    cfg = Path(args.top_cfg) if args.top_cfg else DEFAULT_TOP_CFG
    has_cfg = (cfg / "manyring.csv").exists() and (cfg / "Network_parameter0.csv").exists()
    if args.top_cfg and not has_cfg:
        ap.error(f"--top-cfg {cfg}: needs manyring.csv and Network_parameter0.csv")
    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    real = parse_real_cfg(cfg) if has_cfg else None

    md = parse_md(DOCS / "noc_setup.md")
    cob, links = parse_daw_top(DOCS / "bottom_daw.cfg")
    bottom = json.loads(BOTTOM_FACTS.read_text(encoding="utf-8"))
    bottom_nodes = {n["idx"]: n for n in bottom["three_dio_nodes"]}
    check(sorted(bottom_nodes) == list(range(48)), "bottom facts: three_dio_nodes idx")
    M = build_model(md, real)
    M["conflicts"] = collect_conflicts(md, real)
    diffs = crosscheck(M, md, real)
    svg_text, drawn, info = build_figure(M, md, cob, links, bottom_nodes, real, diffs, out_dir)
    svg_path = out_dir / "top_die_noc_topology.svg"
    svg_path.write_text(svg_text, encoding="utf-8")
    js = build_json(M, md, cob, links, bottom_nodes, drawn, diffs, real)
    (out_dir / "top_die_topology_facts.json").write_text(json.dumps(js, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    p = png(svg_path)
    print("== parsed from docs/noc_setup.md section 3 (L%d-%d) ==" % md["section"])
    print(f" - rings: ring_cnt {md['ring_cnt']} Hring_cnt {md['hring_cnt']} (L{md['line']['ring_cnt']}); CS_NUM {md['cs_num']} Node_list 0..{md['node_list_last']} {md['topology']} (L{md['line']['cs_num']}-{md['line']['topology']})")
    print(f" - reserved CS {md['reserved']} (L{md['line']['reserved']}); weighted_latency=0 links {md['weighted0_links']}, link latency {md['link_latency']} (L{md['line']['weighted']})")
    print(f" - Dat leaf tag: cc {md['leaf_cc']} cw {md['leaf_cw']} (L{md['line']['leaf_cc']}-{md['line']['leaf_cw']})")
    for r in md["aic_rows"]:
        print(f" - AIC row L{r['line']}: ports {[hex(x) for x in r['ports']]} ring {r['ring']} cs {r['cs']}")
    for r in md["coc_rows"]:
        print(f" - COC row L{r['line']}: ports {[hex(x) for x in r['ports']]} ring {r['ring']} cs {r['cs']}")
    print(f" - portIdGroup in md: { {g: [hex(x) for x in v] for g, v in md['portIdGroup'].items()} } (L{md['line']['portIdGroup']}...)" + ("" if len(md["portIdGroup"]) == 8 else "; groups not in md completed by pattern (inferred)"))
    print(f" - ai_core_port_list {[hex(x) for x in md['ai_core_port_list']]}, port_cnt_per_aic {md['port_cnt_per_aic']}, md counts: {md.get('aic_count_md')} AIC / {md.get('coc_count_md')} COC; UP stated L{md['line']['up']}")
    print(f"== daw.cfg: COB_Port_List {len(cob)} top dies x 16 COC ports; 3Dio_link_connect {len(links)} lines (asserted)")
    print(f"== data source: {'REAL ' + real['rel'] if real else 'noc_setup.md (md, unconfirmed)'}; md cross-check differences: {len(diffs)}")
    for d in diffs:
        print("   diff:", d)
    for l in info["log"]:
        print(" -", l)
    print(f" - drawn_counts {drawn}")
    print("outputs:", svg_path, p, out_dir / "top_die_topology_facts.json")


if __name__ == "__main__":
    main()
