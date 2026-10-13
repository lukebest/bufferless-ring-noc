#!/usr/bin/env python3
"""Layout for NoC SimCity, derived from the two authoritative topology drawings.

Reads the machine-readable `data-*` attributes of
  docs/bottom_die_topology/bottom_die_noc_topology.svg  (+ bottom_die_topology_facts.json)
  docs/top_die_topology/top_die_noc_topology.svg        (+ top_die_topology_facts.json)
and turns them into world coordinates for the viz bundle (schema v2).

World: X right, Y up, Z = SVG y (down the page). The bottom die lies in the plane
y = 0; every top die lies in y = TOP_Y, mapped onto its bottom die by a snapped
O(2) transform fitted to the 3DIO/TSV positions. Python 3 stdlib only.
"""
import json
import math
import re
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BOTTOM_SVG = ROOT / "docs" / "bottom_die_topology" / "bottom_die_noc_topology.svg"
BOTTOM_FACTS = ROOT / "docs" / "bottom_die_topology" / "bottom_die_topology_facts.json"
TOP_SVG = ROOT / "docs" / "top_die_topology" / "top_die_noc_topology.svg"
TOP_FACTS = ROOT / "docs" / "top_die_topology" / "top_die_topology_facts.json"

S_B = 0.03            # world units per bottom-die SVG px
TOP_Y = 26.0          # top die plane height
LIFT = 0.45           # CS / path lift above its die plane
BOTTOM_GAP = 24.0     # world gap between bottom die 0 and bottom die 7
PAD_BOTTOM = 1.5      # plate padding (world)
PAD_TOP = 0.8
ARC_SAMPLES = 12
MARGIN = 1.04         # top die extent margin when fitting into its block
NODE_R = {"HA": 7.5, "3DIO": 9.0, "D2D_SLLC": 9.0, "D2U_SLLC": 8.5, "STARS": 11.0}
TOP_AIC = (64.0, 40.0)   # px, width x height
TOP_COC_R = 24.0
TOP_DIO_R = 17.0
BOTTOM_ROLE = {"HA": "ha", "3DIO": "dio", "D2D_SLLC": "d2d", "D2U_SLLC": "d2u", "STARS": "stars"}
BOTTOM_SHAPE = {"HA": "cyl", "3DIO": "oct", "D2D_SLLC": "tri", "D2U_SLLC": "hex", "STARS": "star"}
SIM_ROLE_OK = {"ha": {"ha"}, "dio": {"dio"}, "stars": {"stars"}, "sllc": {"d2d", "d2u"}}
HEIGHT_K = 1.2        # device height = HEIGHT_K * footprint

MATRIX_NAMES = {
    (1, 0, 0, 1): "identity",
    (1, 0, 0, -1): "mirror z (vertical mirror)",
    (-1, 0, 0, 1): "mirror x (horizontal mirror)",
    (-1, 0, 0, -1): "rotate 180",
    (0, -1, 1, 0): "rotate 90",
    (0, 1, -1, 0): "rotate 270",
    (0, 1, 1, 0): "transpose",
    (0, -1, -1, 0): "anti-transpose",
}
SNAP = list(MATRIX_NAMES)


class LayoutError(Exception):
    """The simulator topology and the drawings disagree (or a drawing is malformed)."""


def need(cond, msg):
    if not cond:
        raise LayoutError(msg)


def rel(path):
    path = Path(path).resolve()
    try:
        return str(path.relative_to(ROOT))
    except ValueError:
        return str(path)


# ---------------------------------------------------------------------------
# small geometry helpers
# ---------------------------------------------------------------------------
def dist(a, b):
    return math.hypot(a[0] - b[0], a[1] - b[1])


def seg_dist(p, a, b):
    dx, dy = b[0] - a[0], b[1] - a[1]
    den = dx * dx + dy * dy
    t = 0.0 if den == 0 else max(0.0, min(1.0, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / den))
    return math.hypot(p[0] - (a[0] + t * dx), p[1] - (a[1] + t * dy))


def _orient(a, b, c):
    return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])


def segments_touch(p1, p2, p3, p4, eps=1e-9):
    """True when closed segments p1p2 and p3p4 share any point."""
    d1, d2 = _orient(p3, p4, p1), _orient(p3, p4, p2)
    d3, d4 = _orient(p1, p2, p3), _orient(p1, p2, p4)
    if ((d1 > eps and d2 < -eps) or (d1 < -eps and d2 > eps)) and ((d3 > eps and d4 < -eps) or (d3 < -eps and d4 > eps)):
        return True

    def on_seg(a, b, c):
        return (min(a[0], b[0]) - eps <= c[0] <= max(a[0], b[0]) + eps
                and min(a[1], b[1]) - eps <= c[1] <= max(a[1], b[1]) + eps)

    if abs(d1) <= eps and on_seg(p3, p4, p1):
        return True
    if abs(d2) <= eps and on_seg(p3, p4, p2):
        return True
    if abs(d3) <= eps and on_seg(p1, p2, p3):
        return True
    if abs(d4) <= eps and on_seg(p1, p2, p4):
        return True
    return False


class Frame:
    """world (x, z) = s * M @ (px, py) + t."""

    def __init__(self, m=(1, 0, 0, 1), s=1.0, t=(0.0, 0.0)):
        self.m, self.s, self.t = tuple(m), s, tuple(t)

    def __call__(self, p):
        a, b, c, d = self.m
        return (self.s * (a * p[0] + b * p[1]) + self.t[0], self.s * (c * p[0] + d * p[1]) + self.t[1])

    def size(self, sx, sz):
        """transform an (sx, sz) footprint given in drawing px (world units after scale)."""
        a, b, c, d = self.m
        return (self.s * (abs(a) * sx + abs(b) * sz), self.s * (abs(c) * sx + abs(d) * sz))


# ---------------------------------------------------------------------------
# SVG parsing
# ---------------------------------------------------------------------------
def _local(tag):
    return tag.rsplit("}", 1)[-1]


def _elements(svg_path):
    root = ET.parse(str(svg_path)).getroot()
    for el in root.iter():
        kind = el.get("data-kind")
        if kind:
            yield kind, el


def _f(el, key):
    try:
        return float(el.get(key))
    except (TypeError, ValueError):
        raise LayoutError("svg element <%s %s=...> is missing numeric %s" % (_local(el.tag), el.get("data-kind"), key))


def _port(text):
    return int(text, 16)


_ARC_RE = re.compile(
    r"M\s*([-\d.]+)[ ,]+([-\d.]+)\s*A\s*([-\d.]+)[ ,]+([-\d.]+)\s+([-\d.]+)\s+([01])[ ,]+([01])\s+([-\d.]+)[ ,]+([-\d.]+)")


class Arc:
    def __init__(self, ring, end, el):
        self.ring, self.end = ring, end
        self.c = (_f(el, "data-cx"), _f(el, "data-cy"))
        self.r = _f(el, "data-r")
        m = _ARC_RE.match(el.get("d", ""))
        need(m, "arc ring %s %s: cannot parse path d=%r" % (ring, end, el.get("d")))
        self.p0 = (float(m.group(1)), float(m.group(2)))
        self.p1 = (float(m.group(8)), float(m.group(9)))
        self.sweep = int(m.group(7))
        self.dsgn = 1.0 if self.sweep == 1 else -1.0
        need(abs(dist(self.p0, self.c) - self.r) < 1e-6 and abs(dist(self.p1, self.c) - self.r) < 1e-6,
             "arc ring %s %s: endpoints not on its circle" % (ring, end))
        need(abs(dist(self.p0, self.p1) - 2 * self.r) < 1e-6, "arc ring %s %s is not a semicircle" % (ring, end))
        self.th0 = math.atan2(self.p0[1] - self.c[1], self.p0[0] - self.c[0])

    def point(self, t, reverse=False):
        """point at fraction t of the semicircle going p0->p1 (or p1->p0 when reverse)."""
        if reverse:
            th = self.th0 + self.dsgn * math.pi * (1.0 - t)
        else:
            th = self.th0 + self.dsgn * math.pi * t
        return (self.c[0] + self.r * math.cos(th), self.c[1] + self.r * math.sin(th))


class Lane:
    def __init__(self, el):
        self.ring = int(el.get("data-ring"))
        self.name = el.get("data-lane")
        self.tier = el.get("data-tier")
        self.color = el.get("stroke")
        self.dir = el.get("data-cs-dir")
        a = (_f(el, "x1"), _f(el, "y1"))
        b = (_f(el, "x2"), _f(el, "y2"))
        need(self.dir in ("+x", "-x", "+y", "-y"), "lane ring %s %s: bad data-cs-dir %r" % (self.ring, self.name, self.dir))
        axis = 0 if self.dir[1] == "x" else 1
        lo, hi = (a, b) if a[axis] <= b[axis] else (b, a)
        need(abs(a[1 - axis] - b[1 - axis]) < 1e-6, "lane ring %s %s is not axis-aligned" % (self.ring, self.name))
        self.start, self.end = (lo, hi) if self.dir[0] == "+" else (hi, lo)
        self.axis = axis
        self.sign = 1.0 if self.dir[0] == "+" else -1.0

    def along(self, p):
        return self.sign * p[self.axis]

    def dist(self, p):
        return seg_dist(p, self.start, self.end)


class RingFig:
    """One ring of a drawing, in drawing px."""

    def __init__(self, rid, lanes, arcs):
        self.id = rid
        self.lanes = lanes            # {"A": Lane, "B": Lane}
        self.arcs = arcs              # {"wrap": Arc, "fold": Arc}
        self.cs = {}                  # cs -> (x, y)
        self.cs_lane = {}             # cs -> lane name
        self.tier = lanes["A"].tier
        self.color = lanes["A"].color
        self.n = 0

    def finalize(self):
        n = len(self.cs)
        self.n = n
        need(sorted(self.cs) == list(range(n)), "ring %s: CS ids are not 0..%d" % (self.id, n - 1))
        for cs, p in self.cs.items():
            near = sorted((lane.dist(p), name) for name, lane in self.lanes.items())
            need(near[0][0] < 0.3, "ring %s cs %d (%.1f,%.1f) is not on a lane (nearest %.2f px)" % (self.id, cs, p[0], p[1], near[0][0]))
            self.cs_lane[cs] = near[0][1]
        # CS numbering must increase along each lane's data-cs-dir
        for name, lane in self.lanes.items():
            ids = [cs for cs in range(n) if self.cs_lane[cs] == name]
            need(ids, "ring %s lane %s holds no CS" % (self.id, name))
            need(ids == list(range(ids[0], ids[-1] + 1)), "ring %s lane %s CS ids are not contiguous" % (self.id, name))
            for a, b in zip(ids, ids[1:]):
                need(lane.along(self.cs[b]) > lane.along(self.cs[a]),
                     "ring %s lane %s: CS %d -> %d does not advance along %s" % (self.id, name, a, b, lane.dir))
        # flow: lane A (cs-dir) -> arc -> lane B -> arc -> lane A, by CS index + 1
        self.hop_arc = {}
        crossings = 0
        for i in range(n):
            j = (i + 1) % n
            la, lb = self.lanes[self.cs_lane[i]], self.lanes[self.cs_lane[j]]
            if la is lb:
                continue
            crossings += 1
            found = None
            for arc in self.arcs.values():
                if dist(arc.p0, la.end) < 0.01 and dist(arc.p1, lb.start) < 0.01:
                    found = (arc, False)
                elif dist(arc.p1, la.end) < 0.01 and dist(arc.p0, lb.start) < 0.01:
                    found = (arc, True)
            need(found, "ring %s: CS %d -> %d crosses lanes but no arc joins lane %s end to lane %s start" % (self.id, i, j, la.name, lb.name))
            self.hop_arc[i] = found
        need(crossings == 2, "ring %s: expected 2 lane crossings along CS order, found %d" % (self.id, crossings))
        need(len({id(a[0]) for a in self.hop_arc.values()}) == 2, "ring %s: both crossings use the same arc" % self.id)

    def via_px(self, i):
        """intermediate drawing points from CS i to CS i+1 (empty for a straight hop)."""
        if i not in self.hop_arc:
            return []
        arc, reverse = self.hop_arc[i]
        la = self.lanes[self.cs_lane[i]]
        lb = self.lanes[self.cs_lane[(i + 1) % self.n]]
        pts = [la.end]
        for k in range(1, ARC_SAMPLES + 1):
            pts.append(arc.point(k / (ARC_SAMPLES + 1.0), reverse))
        pts.append(lb.start)
        return pts


def _build_rings(svg_path, cs_els):
    lanes, arcs = {}, {}
    for kind, el in _elements(svg_path):
        if kind == "lane":
            ln = Lane(el)
            lanes.setdefault(ln.ring, {})[ln.name] = ln
        elif kind == "arc":
            ring = int(el.get("data-ring"))
            arcs.setdefault(ring, {})[el.get("data-end")] = Arc(ring, el.get("data-end"), el)
    rings = {}
    for rid, ls in lanes.items():
        need(set(ls) == {"A", "B"}, "ring %d: lanes %s (expected A and B)" % (rid, sorted(ls)))
        need(set(arcs.get(rid, {})) == {"wrap", "fold"}, "ring %d: arcs %s (expected wrap and fold)" % (rid, sorted(arcs.get(rid, {}))))
        rings[rid] = RingFig(rid, ls, arcs[rid])
    for ring, cs, x, y in cs_els:
        need(ring in rings, "cs on unknown ring %d" % ring)
        need(cs not in rings[ring].cs, "duplicate cs ring %d cs %d" % (ring, cs))
        rings[ring].cs[cs] = (x, y)
    for ring in rings.values():
        ring.finalize()
    return rings


def _arc_bbox(arc):
    pts = [arc.point(i / 64.0) for i in range(65)]
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    return min(xs), min(ys), max(xs), max(ys)


class BottomFig:
    def __init__(self, svg_path, facts_path):
        self.svg_path, self.facts_path = Path(svg_path), Path(facts_path)
        need(self.svg_path.exists(), "missing bottom SVG " + str(self.svg_path))
        need(self.facts_path.exists(), "missing bottom facts " + str(self.facts_path))
        self.facts = json.loads(self.facts_path.read_text())
        cs_els, self.rbrg, self.devs = [], [], {}
        for kind, el in _elements(self.svg_path):
            if kind == "cs":
                cs_els.append((int(el.get("data-ring")), int(el.get("data-cs")), _f(el, "data-cx"), _f(el, "data-cy")))
            elif kind == "rbrg":
                h = [int(v) for v in el.get("data-h").split(":")]
                v = [int(x) for x in el.get("data-v").split(":")]
                self.rbrg.append({"h": h, "v": v, "cfg": el.get("data-cfg"),
                                  "pos": (_f(el, "data-cx"), _f(el, "data-cy"))})
            elif kind == "dev":
                port = _port(el.get("data-port"))
                need(port not in self.devs, "bottom SVG: duplicate device port 0x%x" % port)
                self.devs[port] = {"type": el.get("data-type"), "pos": (_f(el, "data-cx"), _f(el, "data-cy")),
                                   "r": _f(el, "data-r"), "idx": el.get("data-idx"), "side": el.get("data-side")}
        self.rings = _build_rings(self.svg_path, cs_els)
        need(len(self.rings) == 28, "bottom SVG: %d rings (expected 28)" % len(self.rings))
        need(sum(r.n for r in self.rings.values()) == 840, "bottom SVG: %d CS (expected 840)" % sum(r.n for r in self.rings.values()))
        need(len(self.rbrg) == 192, "bottom SVG: %d rbrg (expected 192)" % len(self.rbrg))
        need(len(self.devs) == 235, "bottom SVG: %d devices (expected 235)" % len(self.devs))
        for port, d in self.devs.items():
            need(d["type"] in NODE_R, "bottom SVG: unknown device type %r (port 0x%x)" % (d["type"], port))
        # extent of the main figure: arcs + devices (+ CS and ConnectPoints for safety)
        xs, ys = [], []
        for ring in self.rings.values():
            for arc in ring.arcs.values():
                x0, y0, x1, y1 = _arc_bbox(arc)
                xs += [x0, x1]
                ys += [y0, y1]
        for d in self.devs.values():
            xs += [d["pos"][0] - d["r"], d["pos"][0] + d["r"]]
            ys += [d["pos"][1] - d["r"], d["pos"][1] + d["r"]]
        self.ext = (min(xs), min(ys), max(xs), max(ys))
        # facts
        self.fdev = {}
        for d in self.facts["devices"]:
            self.fdev[_port(d["port"])] = d
        need(len(self.fdev) == 235, "bottom facts: %d devices (expected 235)" % len(self.fdev))
        self.plane = {}
        for name, ids in self.facts["planes"].items():
            for r in ids:
                self.plane[r] = name
        need(len(self.plane) == 28, "bottom facts: planes do not cover 28 rings")
        self.dio = {}                 # idx -> node
        self.dio_port = {}            # port -> (idx, "H"|"V")
        for node in self.facts["three_dio_nodes"]:
            self.dio[node["idx"]] = node
            self.dio_port[_port(node["h_port"])] = (node["idx"], "H")
            self.dio_port[_port(node["v_port"])] = (node["idx"], "V")
        need(len(self.dio) == 48, "bottom facts: %d three_dio_nodes (expected 48)" % len(self.dio))
        for port in self.dio_port:
            need(port in self.devs and self.devs[port]["type"] == "3DIO", "3DIO port 0x%x is not a 3DIO glyph in the SVG" % port)

    @property
    def width_px(self):
        return self.ext[2] - self.ext[0]

    @property
    def height_px(self):
        return self.ext[3] - self.ext[1]


class TopFig:
    def __init__(self, svg_path, facts_path):
        self.svg_path, self.facts_path = Path(svg_path), Path(facts_path)
        need(self.svg_path.exists(), "missing top SVG " + str(self.svg_path))
        need(self.facts_path.exists(), "missing top facts " + str(self.facts_path))
        self.facts = json.loads(self.facts_path.read_text())
        cs_els, self.devs, self.diamond, self.reserved = [], {}, {}, []
        for kind, el in _elements(self.svg_path):
            if kind == "cs":
                cs_els.append((int(el.get("data-ring")), int(el.get("data-cs")), _f(el, "data-cx"), _f(el, "data-cy")))
            elif kind == "dev":
                port = _port(el.get("data-port"))
                need(port not in self.devs, "top SVG: duplicate device port 0x%x" % port)
                self.devs[port] = {"type": el.get("data-type"), "ring": int(el.get("data-ring")), "cs": int(el.get("data-cs")),
                                   "pos": (_f(el, "data-cx"), _f(el, "data-cy"))}
            elif kind == "dio-link":
                poly = next((c for c in el.iter() if _local(c.tag) == "polygon"), None)
                need(poly is not None, "top SVG: dio-link without polygon")
                pts = [tuple(float(v) for v in p.split(",")) for p in poly.get("points").split()]
                g = int(el.get("data-g"))
                self.diamond[g] = {"pos": (sum(p[0] for p in pts) / len(pts), sum(p[1] for p in pts) / len(pts)),
                                   "cs": int(el.get("data-cs")), "coc": el.get("data-coc")}
            elif kind == "reserved":
                rect = next((c for c in el.iter() if _local(c.tag) == "rect"), None)
                need(rect is not None, "top SVG: reserved without rect")
                x, y, w, h = (float(rect.get(k)) for k in ("x", "y", "width", "height"))
                self.reserved.append({"name": el.get("data-name"), "cs": int(el.get("data-cs")),
                                      "pos": (x + w / 2, y + h / 2), "box": (x, y, x + w, y + h)})
        self.rings = _build_rings(self.svg_path, cs_els)
        need(sorted(self.rings) == [0, 1] and all(r.n == 21 for r in self.rings.values()), "top SVG: expected 2 rings x 21 CS")
        need(len(self.devs) == 36, "top SVG: %d devices (expected 36)" % len(self.devs))
        need(sorted(self.diamond) == list(range(8)), "top SVG: dio-link g set %s" % sorted(self.diamond))
        need(len(self.reserved) == 3, "top SVG: %d reserved tags (expected 3)" % len(self.reserved))
        # extent: racetracks + glyphs + diamonds (+ CS squares and reserved tags)
        xs, ys = [], []
        for ring in self.rings.values():
            for arc in ring.arcs.values():
                x0, y0, x1, y1 = _arc_bbox(arc)
                xs += [x0, x1]
                ys += [y0, y1]
            for lane in ring.lanes.values():
                xs += [lane.start[0], lane.end[0]]
                ys += [lane.start[1], lane.end[1]]
            for p in ring.cs.values():
                xs += [p[0] - 7, p[0] + 7]
                ys += [p[1] - 7, p[1] + 7]
        for d in self.devs.values():
            hw, hh = (TOP_AIC[0] / 2, TOP_AIC[1] / 2) if d["type"] == "AIC" else (TOP_COC_R, TOP_COC_R)
            xs += [d["pos"][0] - hw, d["pos"][0] + hw]
            ys += [d["pos"][1] - hh, d["pos"][1] + hh]
        for d in self.diamond.values():
            xs += [d["pos"][0] - TOP_DIO_R, d["pos"][0] + TOP_DIO_R]
            ys += [d["pos"][1] - TOP_DIO_R, d["pos"][1] + TOP_DIO_R]
        for r in self.reserved:
            xs += [r["box"][0], r["box"][2]]
            ys += [r["box"][1], r["box"][3]]
        self.ext = (min(xs), min(ys), max(xs), max(ys))
        self.fdev = {_port(d["port"]): d for d in self.facts["devices"]}
        need(len(self.fdev) == 36, "top facts: %d devices (expected 36)" % len(self.fdev))
        self.core_of, self.group_of = {}, {}
        for c in self.facts["aic_cores"]:
            for p in c["ports"]:
                self.core_of[_port(p)] = c["core"]
        for g in self.facts["coc_groups"]:
            for p in g["ports"]:
                self.group_of[_port(p)] = g["group"]


# ---------------------------------------------------------------------------
# top die -> bottom die fit
# ---------------------------------------------------------------------------
def top_bottom_of(die_id):
    """(bottom die id, local index k) for a top die id, or (None, None)."""
    if 1 <= die_id <= 6:
        return 0, die_id - 1
    if 8 <= die_id <= 13:
        return 7, die_id - 8
    return None, None


def procrustes_o2(P, Q):
    """Best orthogonal M (rotation or reflection) with Q ~ M P about the centroids.

    Returns (M as (a,b,c,d), proper_scores). Reflection wins ties: a top die is bonded
    face-to-face, so its mirror image is the physically sensible reading.
    """
    n = len(P)
    pc = (sum(p[0] for p in P) / n, sum(p[1] for p in P) / n)
    qc = (sum(q[0] for q in Q) / n, sum(q[1] for q in Q) / n)
    h = [[0.0, 0.0], [0.0, 0.0]]
    for p, q in zip(P, Q):
        px, py, qx, qy = p[0] - pc[0], p[1] - pc[1], q[0] - qc[0], q[1] - qc[1]
        h[0][0] += qx * px
        h[0][1] += qx * py
        h[1][0] += qy * px
        h[1][1] += qy * py
    rot = math.hypot(h[0][0] + h[1][1], h[1][0] - h[0][1])
    ref = math.hypot(h[0][0] - h[1][1], h[0][1] + h[1][0])
    if ref >= rot - 1e-9 * max(1.0, rot):
        phi = math.atan2(h[0][1] + h[1][0], h[0][0] - h[1][1])
        c, s = math.cos(phi), math.sin(phi)
        m = (c, s, s, -c)
    else:
        th = math.atan2(h[1][0] - h[0][1], h[0][0] + h[1][1])
        c, s = math.cos(th), math.sin(th)
        m = (c, -s, s, c)
    return m, (rot, ref)


def snap_matrix(m):
    """nearest of the 8 axis-aligned orthogonal 2x2 matrices (max Frobenius inner product).

    Ties are broken towards reflections for the same face-to-face reason.
    """
    best, best_key = None, None
    for cand in SNAP:
        score = sum(a * b for a, b in zip(cand, m))
        det = cand[0] * cand[3] - cand[1] * cand[2]
        key = (round(score, 9), 1 if det < 0 else 0)
        if best_key is None or key > best_key:
            best, best_key = cand, key
    return best


class TopPlacement:
    def __init__(self):
        self.die = 0
        self.bottom = 0
        self.k = 0
        self.frame = Frame()
        self.m_raw = None
        self.s_ls = 0.0
        self.s_fit = 0.0
        self.tsv = []
        self.plate = (0, 0, 0, 0)
        self.block = (0, 0, 0, 0)


class Layout:
    def __init__(self, bottom_svg=None, top_svg=None, bottom_facts=None, top_facts=None):
        self.paths = {
            "bottom_svg": Path(bottom_svg) if bottom_svg else BOTTOM_SVG,
            "top_svg": Path(top_svg) if top_svg else TOP_SVG,
            "bottom_facts": Path(bottom_facts) if bottom_facts else None,
            "top_facts": Path(top_facts) if top_facts else None,
        }
        # facts live next to their drawing unless given explicitly
        if self.paths["bottom_facts"] is None:
            self.paths["bottom_facts"] = (BOTTOM_FACTS if bottom_svg is None
                                          else self.paths["bottom_svg"].with_name("bottom_die_topology_facts.json"))
        if self.paths["top_facts"] is None:
            self.paths["top_facts"] = (TOP_FACTS if top_svg is None
                                       else self.paths["top_svg"].with_name("top_die_topology_facts.json"))
        self.bottom = BottomFig(self.paths["bottom_svg"], self.paths["bottom_facts"])
        self.top = TopFig(self.paths["top_svg"], self.paths["top_facts"])
        ext = self.bottom.ext
        self.fig_w = (ext[2] - ext[0]) * S_B
        self.fig_h = (ext[3] - ext[1]) * S_B
        self.bottom_x = {0: 0.0, 7: self.fig_w + BOTTOM_GAP}
        self._check_dio_map()
        self.placements = {}
        for die_id in list(range(1, 7)) + list(range(8, 14)):
            self.placements[die_id] = self._fit_top(die_id)

    # -- bottom --------------------------------------------------------------
    def bottom_frame(self, bottom_id):
        need(bottom_id in self.bottom_x, "unknown bottom die %s" % bottom_id)
        ext = self.bottom.ext
        return Frame((1, 0, 0, 1), S_B, (self.bottom_x[bottom_id] - ext[0] * S_B, -ext[1] * S_B))

    def _check_dio_map(self):
        """bottom idx i -> top die (1 + i//8 | 8 + i//8), link i%8; verified against both facts files."""
        for node in self.bottom.dio.values():
            i = node["idx"]
            need(node["top_die"] == 1 + i // 8 and node["top_io"] == i % 8,
                 "bottom facts three_dio idx %d: top_die/top_io %s/%s violate the idx//8, idx%%8 rule" % (i, node["top_die"], node["top_io"]))
        for link in self.top.facts["dio_links"]:
            base = 1 if link["bottom_die"] == 0 else 8
            need(link["bottom_die"] in (0, 7), "top facts dio_links: bottom die %s" % link["bottom_die"])
            need(link["top_die"] == base + link["bottom_idx"] // 8 and link["top_io"] == link["bottom_idx"] % 8,
                 "top facts dio_link bottom %s idx %s -> top %s io %s violates the mapping" % (
                     link["bottom_die"], link["bottom_idx"], link["top_die"], link["top_io"]))
            node = self.bottom.dio[link["bottom_idx"]]
            need(_port(link["bottom_h_port"]) == _port(node["h_port"]) and _port(link["bottom_v_port"]) == _port(node["v_port"]),
                 "dio_link idx %d H/V ports differ between the two facts files" % link["bottom_idx"])

    def tsv_targets(self, bottom_id, k):
        """Q_g: world midpoint of the H and V 3DIO glyphs of bottom idx 8k+g."""
        frame = self.bottom_frame(bottom_id)
        out = []
        for g in range(8):
            node = self.bottom.dio[8 * k + g]
            h = frame(self.bottom.devs[_port(node["h_port"])]["pos"])
            v = frame(self.bottom.devs[_port(node["v_port"])]["pos"])
            out.append(((h[0] + v[0]) / 2, (h[1] + v[1]) / 2))
        return out

    def block_rect(self, bottom_id, k):
        """world rectangle (x0, z0, x1, z1) = 2 H-ring pairs x 4 V-ring pairs of the 3DIO floorplan block."""
        nodes = [self.bottom.dio[8 * k + g] for g in range(8)]
        hp = sorted({n["h_rings"][0] // 2 for n in nodes})
        vp = sorted({(n["v_rings"][0] - 12) // 2 for n in nodes})
        need(len(hp) == 2 and hp[1] == hp[0] + 1 and len(vp) == 4 and vp[3] == vp[0] + 3,
             "top %d: 3DIO block is not 2 H pairs x 4 V pairs (H %s, V %s)" % (k + 1, hp, vp))
        band = 2 - hp[0] // 2
        need({n["band"] for n in nodes} == {band}, "top %d: facts band disagrees with H pairs" % (k + 1))
        half = vp[0] // 4
        x0 = self.bottom_x[bottom_id] + half * self.fig_w / 2
        z0 = band * self.fig_h / 3
        return (x0, z0, x0 + self.fig_w / 2, z0 + self.fig_h / 3)

    def _fit_top(self, die_id):
        bottom_id, k = top_bottom_of(die_id)
        pl = TopPlacement()
        pl.die, pl.bottom, pl.k = die_id, bottom_id, k
        P = [self.top.diamond[g]["pos"] for g in range(8)]
        Q = self.tsv_targets(bottom_id, k)
        m_raw, _scores = procrustes_o2(P, Q)
        pl.m_raw = m_raw
        m = snap_matrix(m_raw)
        pc = (sum(p[0] for p in P) / 8, sum(p[1] for p in P) / 8)
        qc = (sum(q[0] for q in Q) / 8, sum(q[1] for q in Q) / 8)
        num = den = 0.0
        a, b, c, d = m
        for p, q in zip(P, Q):
            px, py = p[0] - pc[0], p[1] - pc[1]
            mx, mz = a * px + b * py, c * px + d * py
            num += mx * (q[0] - qc[0]) + mz * (q[1] - qc[1])
            den += px * px + py * py
        pl.s_ls = num / den
        ext = self.top.ext
        w_px, h_px = ext[2] - ext[0], ext[3] - ext[1]
        tw, th = (w_px, h_px) if abs(a) > 0.5 else (h_px, w_px)    # extent in the placed orientation
        block = self.block_rect(bottom_id, k)
        pl.block = block
        pl.s_fit = min((block[2] - block[0]) / (tw * MARGIN), (block[3] - block[1]) / (th * MARGIN))
        s = min(pl.s_ls, pl.s_fit)
        need(s > 0, "top %d: non-positive fitted scale %g (matrix %s)" % (die_id, s, m))
        probe = Frame(m, s, (0.0, 0.0))
        pcw = probe(pc)
        pl.frame = Frame(m, s, (qc[0] - pcw[0], qc[1] - pcw[1]))
        pl.tsv = [dist(pl.frame(p), q) for p, q in zip(P, Q)]
        corners = [pl.frame((x, y)) for x in (ext[0], ext[2]) for y in (ext[1], ext[3])]
        pl.extent_world = (min(c[0] for c in corners), min(c[1] for c in corners),
                           max(c[0] for c in corners), max(c[1] for c in corners))
        e = pl.extent_world
        pl.plate = (e[0] - PAD_TOP, e[1] - PAD_TOP, e[2] + PAD_TOP, e[3] + PAD_TOP)
        return pl

    # -- reports -------------------------------------------------------------
    def plate_overlaps(self, die_ids=None):
        ids = sorted(die_ids if die_ids is not None else self.placements)
        bad = []
        for i, a in enumerate(ids):
            for b in ids[i + 1:]:
                pa, pb = self.placements[a].plate, self.placements[b].plate
                if min(pa[2], pb[2]) - max(pa[0], pb[0]) > 1e-9 and min(pa[3], pb[3]) - max(pa[1], pb[1]) > 1e-9:
                    bad.append((a, b))
        return bad

    def die_world(self, die_id):
        """(Frame, y plane) of a die."""
        if die_id in self.bottom_x:
            return self.bottom_frame(die_id), 0.0
        need(die_id in self.placements, "no layout for die %s" % die_id)
        return self.placements[die_id].frame, TOP_Y

    def ring_world(self, die_id, ring_id):
        """world geometry of a ring: cs [(x,y,z)], via per cs, lane segments, arcs."""
        frame, plane = self.die_world(die_id)
        fig = self.bottom if die_id in self.bottom_x else self.top
        ring = fig.rings[ring_id]
        y = plane + LIFT
        cs = []
        for i in range(ring.n):
            x, z = frame(ring.cs[i])
            cs.append((x, y, z))
        via = []
        for i in range(ring.n):
            pts = []
            for p in ring.via_px(i):
                x, z = frame(p)
                pts.append((x, y, z))
            via.append(pts)
        return ring, cs, via

    def ring_path_report(self, die_id, ring_id):
        """self-check one ring path. Returns a dict of results (all booleans/ints)."""
        frame, plane = self.die_world(die_id)
        ring, cs, via = self.ring_world(die_id, ring_id)
        n = ring.n
        poly = []
        for i in range(n):
            poly.append(cs[i])
            poly.extend(via[i])
        # closure: cs + via over the whole ring ends with a straight hop back onto cs[0]
        lanes_w = [(frame(l.start), frame(l.end)) for l in ring.lanes.values()]
        last = (poly[-1][0], poly[-1][2])
        first = (cs[0][0], cs[0][2])
        closed = (len(poly) == n + sum(len(v) for v in via)
                  and any(seg_dist(last, a, b) < 1e-9 and seg_dist(first, a, b) < 1e-9 for a, b in lanes_w))
        pts2 = [(p[0], p[2]) for p in poly]
        # via points on the racetrack
        lanes = [(frame(l.start), frame(l.end)) for l in ring.lanes.values()]
        arcs = []
        for arc in ring.arcs.values():
            c = frame(arc.c)
            r = arc.r * frame.s
            mid = frame(arc.point(0.5))
            arcs.append((c, r, (mid[0] - c[0], mid[1] - c[1])))
        worst = 0.0
        for pts in via:
            for p in pts:
                q = (p[0], p[2])
                dmin = min(seg_dist(q, a, b) for a, b in lanes)
                for c, r, bulge in arcs:
                    off = (q[0] - c[0]) * bulge[0] + (q[1] - c[1]) * bulge[1]
                    if off >= -1e-9:
                        dmin = min(dmin, abs(dist(q, c) - r))
                worst = max(worst, dmin)
        # CS themselves sit on a lane
        cs_worst = max(min(seg_dist((p[0], p[2]), a, b) for a, b in lanes) for p in cs)
        # every CS->CS hop stays on its lane or crosses exactly one via
        hops = sum(1 for v in via if v)
        # non-self-intersecting closed polyline
        m = len(pts2)
        crossings = 0
        for i in range(m):
            a, b = pts2[i], pts2[(i + 1) % m]
            for j in range(i + 1, m):
                if j == i + 1 or (i == 0 and j == m - 1):
                    continue
                if segments_touch(a, b, pts2[j], pts2[(j + 1) % m]):
                    crossings += 1
        return {"cs": n, "via": sum(len(v) for v in via), "crossHops": hops, "closed": bool(closed),
                "maxViaOffTrack": worst, "maxCsOffLane": cs_worst, "selfIntersections": crossings,
                "ok": bool(closed and hops == 2 and worst <= 1e-6 and cs_worst <= 1e-6 and crossings == 0)}


# ---------------------------------------------------------------------------
# simulator topology <-> drawing assertions
# ---------------------------------------------------------------------------
def _places(dev):
    seen, out = set(), []
    for ring, cs, *_ in dev["places"]:
        if (ring, cs) not in seen:
            seen.add((ring, cs))
            out.append((ring, cs))
    return out


def validate_topology(layout, topo):
    """Assert the simulator topology and the two drawings describe the same machine."""
    bottom, top = layout.bottom, layout.top
    dies = {d["id"]: d for d in topo["dies"]}
    for did, die in dies.items():
        if die["type"] == "bottom":
            need(did in layout.bottom_x, "sim bottom die %d has no layout (only bottom dies %s are drawn)" % (did, sorted(layout.bottom_x)))
        else:
            need(did in layout.placements, "sim top die %d has no layout (top dies 1-6 and 8-13 only)" % did)
        fig = bottom if die["type"] == "bottom" else top
        need(len(die["rings"]) == len(fig.rings), "die %d: sim has %d rings, drawing has %d" % (did, len(die["rings"]), len(fig.rings)))
        for ring in die["rings"]:
            need(ring["id"] in fig.rings, "die %d ring %d missing from the %s drawing" % (did, ring["id"], die["type"]))
            f = fig.rings[ring["id"]]
            need(ring["cs_count"] == f.n, "die %d ring %d: sim cs_count %d != drawing %d" % (did, ring["id"], ring["cs_count"], f.n))
            n = f.n
            need(ring["cw"] == [(i + 1) % n for i in range(n)] and ring["cc"] == [(i - 1) % n for i in range(n)],
                 "die %d ring %d: sim cc/cw are not (i-1)%%n / (i+1)%%n" % (did, ring["id"]))
    for st in topo["stations"]:
        fig = bottom if dies[st["die"]]["type"] == "bottom" else top
        need(st["cs"] in fig.rings[st["ring"]].cs, "sim station die %d ring %d cs %d has no drawing point" % (st["die"], st["ring"], st["cs"]))

    # ConnectPoints: sim connects subset of the drawing's RBRG set
    want = {(b["h"][0], b["h"][1], b["v"][0], b["v"][1]) for b in bottom.rbrg}
    need(len(want) == 192, "drawing has %d distinct rbrg (expected 192)" % len(want))
    got = {}
    for con in topo["connects"]:
        hring = next(d for d in topo["dies"] if d["id"] == con["die"])["hring_cnt"]
        a = (con["src_ring"], con["src_cs"], con["dst_ring"], con["dst_cs"])
        if a[0] >= hring:
            a = (a[2], a[3], a[0], a[1])
        got.setdefault(con["die"], set()).add(a)
    for did, s in got.items():
        need(did in layout.bottom_x, "sim connects on non-bottom die %d" % did)
        extra = s - want
        need(not extra, "die %d: %d sim connects are not in the drawing's rbrg set, e.g. %s" % (did, len(extra), sorted(extra)[:3]))
    for did, die in dies.items():
        if die["type"] == "bottom":
            need(len(got.get(did, ())) == 192, "bottom die %d: %d sim connects (drawing has 192)" % (did, len(got.get(did, ()))))

    # devices
    by_die = {}
    for dev in topo["devices"]:
        by_die.setdefault(dev["die"], []).append(dev)
    for did, die in dies.items():
        devs = by_die.get(did, [])
        if die["type"] == "bottom":
            seen = {}
            for dev in devs:
                need(dev["port"] not in seen, "bottom %d: duplicate sim port 0x%x" % (did, dev["port"]))
                seen[dev["port"]] = dev
            need(set(seen) == set(bottom.devs), "bottom %d: sim ports differ from the drawing (%d vs %d; e.g. missing %s extra %s)" % (
                did, len(seen), len(bottom.devs),
                [hex(p) for p in sorted(set(bottom.devs) - set(seen))[:3]], [hex(p) for p in sorted(set(seen) - set(bottom.devs))[:3]]))
            for port, dev in seen.items():
                typ = bottom.devs[port]["type"]
                need(BOTTOM_ROLE[typ] in SIM_ROLE_OK.get(dev["role"], set()),
                     "bottom %d port 0x%x: sim role %s but drawing says %s" % (did, port, dev["role"], typ))
                f = {(a["ring"], a["cs"]) for a in bottom.fdev[port]["attach"]}
                need(f == set(_places(dev)), "bottom %d port 0x%x (%s): sim attach %s != facts %s" % (did, port, typ, sorted(_places(dev)), sorted(f)))
        else:
            seen = {dev["port"]: dev for dev in devs}
            need(len(seen) == len(devs), "top %d: duplicate sim ports" % did)
            real = {p: d for p, d in seen.items() if d["role"] in ("aic", "coc")}
            need(set(real) == set(top.devs), "top %d: sim AIC/COC ports differ from the drawing (%d vs %d)" % (did, len(real), len(top.devs)))
            for port, dev in real.items():
                typ = top.devs[port]["type"].lower()
                need(dev["role"] == typ, "top %d port 0x%x: sim role %s but drawing says %s" % (did, port, dev["role"], typ))
                f = (top.fdev[port]["ring"], top.fdev[port]["cs"])
                need(set(_places(dev)) == {f}, "top %d port 0x%x: sim attach %s != facts %s" % (did, port, _places(dev), f))
            dios = sorted(p for p, d in seen.items() if d["role"] == "dio")
            need(dios == list(range(0x50, 0x58)), "top %d: sim 3DIO ports %s are not exactly 0x50..0x57" % (did, [hex(p) for p in dios]))
            other = [p for p, d in seen.items() if d["role"] not in ("aic", "coc", "dio")]
            need(not other, "top %d: unexpected sim device roles on ports %s" % (did, [hex(p) for p in other]))

    # links
    for link in topo["links"]:
        g = link["top_port"] - 0x50
        need(0 <= g < 8, "link top port 0x%x is not 0x50..0x57" % link["top_port"])
        bid, k = top_bottom_of(link["top_die"])
        need(bid == link["bot_die"], "link: top die %d sits on bottom %s, sim says %s" % (link["top_die"], bid, link["bot_die"]))
        idx = 8 * k + g
        node = bottom.dio[idx]
        need(link["bot_port"] == _port(node["h_port"]) and link["bot_port2"] == _port(node["v_port"]),
             "link top %d g%d: sim bottom ports 0x%x/0x%x != facts idx %d 0x%s/0x%s" % (
                 link["top_die"], g, link["bot_port"], link["bot_port2"], idx, node["h_port"], node["v_port"]))
    return True


# ---------------------------------------------------------------------------
# bundle geometry
# ---------------------------------------------------------------------------
def _r(v, n=3):
    return round(v, n)


def _pt(p, n=3):
    return [round(p[0], n), round(p[1], n), round(p[2], n)]


def _attach_text(attach):
    """[(ring, cs)] -> 'ring12/13 CS5' or 'ring13 CS18 + ring14 CS16'."""
    groups = {}
    for ring, cs in attach:
        groups.setdefault(cs, []).append(ring)
    parts = []
    for cs, rings in groups.items():
        parts.append("ring%s CS%d" % ("/".join(str(r) for r in rings), cs))
    return " + ".join(parts)


def build_geometry(layout, topo):
    """Everything the viewer draws, in world coordinates (see schema v2 in viz/README)."""
    validate_topology(layout, topo)
    bottom, top = layout.bottom, layout.top
    present = {d["id"]: d for d in topo["dies"]}
    sim_dev = {(d["die"], d["port"]): d for d in topo["devices"]}
    top_ids = sorted(i for i, d in present.items() if d["type"] == "top")
    bottom_ids = sorted(i for i, d in present.items() if d["type"] == "bottom")

    dies_out, devices, connects, tags, anchor, links = [], [], [], [], {}, []
    ring_reports = {}
    cs_pitches, cs_pitches_top = [], []

    # ---- dies and rings
    mins, maxs = [1e18] * 3, [-1e18] * 3

    def take(p):
        for i in range(3):
            mins[i] = min(mins[i], p[i])
            maxs[i] = max(maxs[i], p[i])

    for die in topo["dies"]:
        did = die["id"]
        frame, plane = layout.die_world(did)
        is_bottom = die["type"] == "bottom"
        rings_out = []
        for sim_ring in die["rings"]:
            rep = layout.ring_path_report(did, sim_ring["id"])
            ring_reports["%d:%d" % (did, sim_ring["id"])] = rep
            need(rep["ok"], "ring path self-check failed on die %d ring %d: %s" % (did, sim_ring["id"], rep))
            fig, cs, via = layout.ring_world(did, sim_ring["id"])
            for p in cs:
                take(p)
            for pts in via:
                for p in pts:
                    take(p)
            for i in range(fig.n):
                j = (i + 1) % fig.n
                if fig.cs_lane[i] == fig.cs_lane[j]:
                    (cs_pitches if is_bottom else cs_pitches_top).append(
                        dist((cs[i][0], cs[i][2]), (cs[j][0], cs[j][2])))
            rings_out.append({
                "id": sim_ring["id"], "horizontal": sim_ring["horizontal"],
                "cs": [_pt(p) for p in cs], "cc": sim_ring["cc"], "cw": sim_ring["cw"],
                "via": [[_pt(p) for p in pts] for pts in via],
                "color": fig.color, "tier": fig.tier,
                "plane": bottom.plane[sim_ring["id"]] if is_bottom else "",
            })
        if is_bottom:
            x0 = layout.bottom_x[did]
            plate = [x0 - PAD_BOTTOM, -PAD_BOTTOM, x0 + layout.fig_w + PAD_BOTTOM, layout.fig_h + PAD_BOTTOM]
            origin = [x0, 0.0, 0.0]
            label = "Bottom %d" % did
            xform = None
        else:
            pl = layout.placements[did]
            plate = list(pl.plate)
            o = pl.frame((0.0, 0.0))
            origin = [o[0], TOP_Y, o[1]]
            label = "Top %d · on Bottom %d" % (did, pl.bottom)
            xform = {"m": [int(v) for v in pl.frame.m], "s": pl.frame.s, "t": [pl.frame.t[0], pl.frame.t[1]]}
        for x, z in ((plate[0], plate[1]), (plate[2], plate[3])):
            take((x, plane, z))
        entry = {"id": did, "type": die["type"], "origin": [_r(v) for v in origin],
                 "plate": [_r(v) for v in plate], "y": plane, "label": label}
        if xform:
            entry["xform"] = {"m": xform["m"], "s": round(xform["s"], 6), "t": [_r(xform["t"][0]), _r(xform["t"][1])]}
        entry["rings"] = rings_out
        dies_out.append(entry)

    # ---- connect points and tags
    for did in bottom_ids:
        frame, plane = layout.die_world(did)
        for b in bottom.rbrg:
            x, z = frame(b["pos"])
            p = (x, plane + LIFT, z)
            take(p)
            connects.append({"die": did, "pos": _pt(p), "cfg": b["cfg"], "h": list(b["h"]), "v": list(b["v"])})
    for did in top_ids:
        frame, plane = layout.die_world(did)
        for r in top.reserved:
            x, z = frame(r["pos"])
            p = (x, plane + LIFT, z)
            take(p)
            tags.append({"die": did, "pos": _pt(p), "text": r["name"]})

    # ---- devices
    pos_of = {}            # (die, port) -> [x, y, z] (unrounded)
    for dev in topo["devices"]:
        did, port = dev["die"], dev["port"]
        if did not in present:
            continue
        frame, plane = layout.die_world(did)
        attach = _places(dev)
        if present[did]["type"] == "bottom":
            svg = bottom.devs[port]
            typ = svg["type"]
            x, z = frame(svg["pos"])
            foot = 2 * NODE_R[typ] * S_B
            size = [foot, HEIGHT_K * foot, foot]
            role, shape = BOTTOM_ROLE[typ], BOTTOM_SHAPE[typ]
            note = (bottom.fdev[port].get("note") or "").strip()
            where = _attach_text(attach)
            if typ == "3DIO":
                idx, side = bottom.dio_port[port]
                tdie = (1 if did == 0 else 8) + idx // 8
                label = "3DIO idx %d %s-port 0x%x ⇄ Top %d link %d" % (idx, side, port, tdie, idx % 8)
            else:
                names = {"HA": "HA", "D2D_SLLC": "D2D", "D2U_SLLC": "D2U", "STARS": "STARS"}
                label = "%s 0x%x · %s" % (names[typ], port, where)
                if note:
                    label += " · " + note
        else:
            pl = layout.placements[did]
            if dev["role"] in ("aic", "coc"):
                svg = top.devs[port]
                x, z = frame(svg["pos"])
                if svg["type"] == "AIC":
                    sx, sz = frame.size(*TOP_AIC)
                    size = [sx, HEIGHT_K * min(sx, sz), sz]
                    role, shape = "aic", "box"
                    label = "AIC 0x%x · core %d · ring%d CS%d" % (port, top.core_of[port], svg["ring"], svg["cs"])
                else:
                    d = 2 * TOP_COC_R * frame.s
                    size = [d, HEIGHT_K * d, d]
                    role, shape = "coc", "cyl"
                    label = "COC 0x%x · grp %d · ring%d CS%d" % (port, top.group_of[port], svg["ring"], svg["cs"])
            else:
                g = port - 0x50
                x, z = frame(top.diamond[g]["pos"])
                d = 2 * TOP_DIO_R * frame.s
                size = [d, HEIGHT_K * d, d]
                role, shape = "dio", "oct"
                idx = 8 * pl.k + g
                cs_txt = "/".join("CS%d" % c for c in sorted({c for _r_, c in attach}))
                label = "3DIO link %d (0x%x) ⇄ Bottom %d idx %d · sim attach %s" % (g, port, pl.bottom, idx, cs_txt)
        p = (x, plane + size[1] / 2, z)
        take(p)
        pos_of[(did, port)] = p
        devices.append({"die": did, "role": role, "port": port, "pos": _pt(p),
                        "size": [_r(v, 4) for v in size], "shape": shape, "label": label,
                        "attach": [[r, c] for r, c in attach]})
        if role == "dio":
            for r, c in attach:
                key = "%d:%d:%d" % (did, r, c)
                need(key not in anchor, "tsvAnchor collision at %s (two dio devices on one CS)" % key)
                anchor[key] = _pt(p)

    # ---- TSV links: top dio device -> bottom H-port 3DIO device
    for link in topo["links"]:
        a = pos_of.get((link["top_die"], link["top_port"]))
        b = pos_of.get((link["bot_die"], link["bot_port"]))
        if not a or not b:
            continue
        g = link["top_port"] - 0x50
        _bid, k = top_bottom_of(link["top_die"])
        links.append({"a": _pt(a), "b": _pt(b), "topDie": link["top_die"], "botDie": link["bot_die"],
                      "g": g, "idx": 8 * k + g})

    # ---- layout meta / checks
    tops = {}
    for did in top_ids:
        pl = layout.placements[did]
        e = pl.extent_world
        blk = pl.block
        tops[str(did)] = {
            "bottom": pl.bottom, "k": pl.k,
            "matrix": [int(v) for v in pl.frame.m],
            "kind": MATRIX_NAMES[tuple(int(v) for v in pl.frame.m)],
            "scale": round(pl.frame.s, 6), "scaleLS": round(pl.s_ls, 6), "scaleFit": round(pl.s_fit, 6),
            "tsvMean": round(sum(pl.tsv) / len(pl.tsv), 3), "tsvMax": round(max(pl.tsv), 3),
            "plate": [_r(v) for v in pl.plate],
            "inBlock": bool(e[0] >= blk[0] - 1e-6 and e[1] >= blk[1] - 1e-6 and e[2] <= blk[2] + 1e-6 and e[3] <= blk[3] + 1e-6),
        }
    overlaps = layout.plate_overlaps(top_ids)
    need(not overlaps, "top die plates overlap: %s" % overlaps)
    check_layout = {
        "topDies": tops,
        "plateOverlaps": [list(o) for o in overlaps],
        "ringPaths": {"rings": len(ring_reports), "allOk": all(r["ok"] for r in ring_reports.values()),
                      "maxViaOffTrack": max([r["maxViaOffTrack"] for r in ring_reports.values()] or [0.0]),
                      "selfIntersections": sum(r["selfIntersections"] for r in ring_reports.values())},
        "csPerDie": {str(d["id"]): sum(r["cs_count"] for r in d["rings"]) for d in topo["dies"]},
        "assertions": ["sim ring cs_count == SVG CS count", "sim stations have SVG points", "sim connects subset of SVG rbrg",
                       "bottom device ports and attach == facts", "top AIC/COC ports and attach == facts",
                       "top extra 3DIO ports == 0x50..0x57", "3DIO idx->top/link mapping", "ring paths closed, on track, simple",
                       "top plates disjoint"],
    }
    # tight pitch = minimum same-lane adjacent CS distance (the median is dominated by corridor gaps)
    cs_pitch = min(cs_pitches) if cs_pitches else 0.0
    cs_pitch_top = min(cs_pitches_top) if cs_pitches_top else 0.0
    meta_layout = {
        "source": [rel(layout.paths["bottom_svg"]), rel(layout.paths["top_svg"]),
                   rel(layout.paths["bottom_facts"]), rel(layout.paths["top_facts"])],
        "sB": S_B, "topY": TOP_Y, "csPitch": round(cs_pitch, 4),
        "csPitchTop": round(cs_pitch_top, 4),
    }
    return {
        "dies": dies_out, "devices": devices, "links": links, "connects": connects, "tags": tags,
        "tsvAnchor": anchor, "layout": meta_layout, "checkLayout": check_layout,
        "bounds": {"min": [round(v, 2) for v in mins], "max": [round(v, 2) for v in maxs]},
    }
