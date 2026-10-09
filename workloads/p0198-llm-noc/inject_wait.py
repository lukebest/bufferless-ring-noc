#!/usr/bin/env python3
"""Per-CS injection-wait from existing soc_sim dumps.

Does not instrument the locked ring model. Counters come from
C/out/core_ring_counts.csv (library TCsHighWay):

    inject_succ     = m_niInputCnt
    inject_fail_cc  = m_inputFailCntList[local][CC]   (blocked CC cycles)
    inject_fail_cw  = m_inputFailCntList[local][CW]   (blocked CW cycles)
    inject_fail     = fail_cc + fail_cw               (cycle × direction events)

Wait metric (explicit):
    wait_<dir> = inject_fail_<dir> / inject_succ
    = blocked cycles per successful injection, one direction.
    wait_ratio_cc_plus_cw = (fail_cc+fail_cw)/succ
    is a *ratio* of cycle×direction events per success, not a cycle count.

Per-attempt latency distribution is not in the dump. `cs_mean_second_largest`
is the 2nd-largest of the N CS means on that ring (for N=10 AIC CS this is
the same index as percentile(..., 99): i=int(0.99*9)=8). Do not call it p99.
"""
from __future__ import annotations

import argparse
import csv
import json
import math
from collections import defaultdict
from pathlib import Path

# Top-die AIC ConnectDev CS, ring 0 even ports / ring 1 odd ports.
# Source: tests/soc_sim/gen_config.py:348-353 aic_map.
AIC_CS_RING0 = {
    0x0: 0, 0x2: 2, 0x4: 4, 0x6: 6, 0x8: 8,
    0xa: 11, 0xc: 13, 0xe: 15, 0x10: 17, 0x12: 19,
}
CHANNEL_NAME = {0: "req", 1: "rsp", 2: "snp", 3: "dat"}


def percentile(xs, p):
    if not xs:
        return None
    xs = sorted(xs)
    i = int(p / 100.0 * (len(xs) - 1))
    return xs[min(i, len(xs) - 1)]


def lin_slope(xs, ys):
    n = len(xs)
    if n < 2:
        return None
    mx = sum(xs) / n
    my = sum(ys) / n
    den = sum((x - mx) ** 2 for x in xs)
    if den == 0:
        return 0.0
    return sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / den


def parse_manyring(path: Path) -> dict:
    """port_raw -> list of (ring, cs, side) from every ConnectDev triple.

    1x2 3DIO lists both rings. Do not keep only the first triple.
    """
    out = {}
    if not path.exists():
        return out
    for line in path.read_text().splitlines():
        parts = line.split()
        if len(parts) < 6 or parts[0] != "ConnectDev":
            continue
        if parts[1] not in ("AIC", "HA", "3DIO"):
            continue
        try:
            port = int(parts[2], 0)
        except ValueError:
            continue
        slots = []
        i = 3
        while i + 2 < len(parts):
            side = parts[i + 2]
            if side not in ("UP", "DOWN"):
                break
            try:
                ring = int(parts[i], 0)
                cs = int(parts[i + 1], 0)
            except ValueError:
                break
            slot = (ring, cs, side)
            if slot not in slots:
                slots.append(slot)
            i += 3
        if slots:
            out[port] = slots
    return out


def die_kind(die: int) -> str:
    """topology.md:20 / TDaw: bottoms 0,7; tops 1-6 and 8-13."""
    if die in (0, 7):
        return "bottom"
    return "top"


def dio_half(role: str, die: int) -> str:
    """Export 3DIO as its two halves: top-die ports vs bottom-die ports."""
    if role != "dio":
        return role
    return "dio_top" if die_kind(die) == "top" else "dio_bot"


def load_core_rows(run_dir: Path):
    path = run_dir / "C" / "out" / "core_ring_counts.csv"
    if not path.exists():
        return []
    with path.open() as fh:
        return list(csv.DictReader(fh))


def worst_node(run_dir: Path) -> dict:
    path = run_dir / "C" / "out" / "rank_summary.csv"
    if not path.exists():
        return {"worst_node_rank": None, "worst_node_makespan_ns": None,
                "worst_node_p99_ns": None}
    rows = list(csv.DictReader(path.open()))
    if not rows:
        return {"worst_node_rank": None, "worst_node_makespan_ns": None,
                "worst_node_p99_ns": None}
    def f(row, key):
        try:
            return float(row.get(key) or 0)
        except ValueError:
            return 0.0
    worst = max(rows, key=lambda r: f(r, "makespan_ns"))
    return {
        "worst_node_rank": int(float(worst.get("rank") or 0)),
        "worst_node_makespan_ns": f(worst, "makespan_ns"),
        "worst_node_p99_ns": f(worst, "lat_p99"),
    }


def _wait(succ, fail):
    """blocked cycles (or cycle×direction events) per successful injection."""
    if succ > 0:
        return fail / succ, "finite"
    if fail > 0:
        return None, "inf"
    return None, "zero_over_zero"


def analyze_run(run_dir: Path, write=True) -> dict:
    run_dir = Path(run_dir)
    top_map = parse_manyring(
        run_dir / "config" / "parameter_AI_top" / "ring_cfg" / "manyring.csv")
    bot_map = parse_manyring(
        run_dir / "config" / "parameter_AI_bottom" / "ring_cfg" / "manyring.csv")
    port_cs = dict(bot_map)
    port_cs.update(top_map)
    for raw, cs in AIC_CS_RING0.items():
        port_cs.setdefault(raw, [(0 if raw % 2 == 0 else 1, cs, "UP")])

    # key: (role, die, ring, cs, channel) -> counts
    # Dump already selects the attached local; do not mix UP+DOWN on a shared CS.
    agg = defaultdict(lambda: {
        "inject_succ": 0, "inject_fail": 0, "inject_fail_cc": 0,
        "inject_fail_cw": 0, "inject_attempt": 0, "fc_blocked": 0,
        "has_dir": False,
    })
    for row in load_core_rows(run_dir):
        role = row.get("role")
        if role not in ("aic", "ha", "dio"):
            continue
        try:
            raw = int(row["raw"])
            ring = int(row["ring"])
            ch = int(row["channel"])
            port = int(row["port"])
            succ = int(row.get("inject_succ") or 0)
            fail = int(row.get("inject_fail") or 0)
            att = int(row.get("inject_attempt") or 0)
            fcb = int(row.get("fc_blocked") or 0)
        except (TypeError, ValueError, KeyError):
            continue
        die = port >> 16
        if "cs" in row and row.get("cs") not in (None, ""):
            try:
                cs = int(row["cs"])
            except ValueError:
                mapped = port_cs.get(raw) or []
                cs = mapped[0][1] if mapped else raw
        else:
            mapped = port_cs.get(raw) or []
            match = next((s for s in mapped if s[0] == ring), None)
            cs = match[1] if match else (mapped[0][1] if mapped else raw)
        cell = agg[(role, die, ring, cs, ch)]
        cell["inject_succ"] += succ
        cell["inject_fail"] += fail
        cell["inject_attempt"] += att
        cell["fc_blocked"] += fcb
        if "inject_fail_cc" in row or "inject_fail_cw" in row:
            cell["has_dir"] = True
            cell["inject_fail_cc"] += int(row.get("inject_fail_cc") or 0)
            cell["inject_fail_cw"] += int(row.get("inject_fail_cw") or 0)

    rows = []
    for (role, die, ring, cs, ch), v in sorted(agg.items()):
        succ = v["inject_succ"]
        fail = v["inject_fail"]
        wait_sum, tag_sum = _wait(succ, fail)
        wait_cc, tag_cc = _wait(succ, v["inject_fail_cc"]) if v["has_dir"] else (None, "no_dir")
        wait_cw, tag_cw = _wait(succ, v["inject_fail_cw"]) if v["has_dir"] else (None, "no_dir")
        rows.append({
            "role": role, "die": die, "die_kind": die_kind(die),
            "dio_half": dio_half(role, die),
            "ring": ring, "cs": cs, "channel": ch,
            "channel_name": CHANNEL_NAME.get(ch, str(ch)),
            "inject_succ": succ, "inject_fail": fail,
            "inject_fail_cc": v["inject_fail_cc"], "inject_fail_cw": v["inject_fail_cw"],
            "inject_attempt": v["inject_attempt"],
            "fc_blocked": v["fc_blocked"],
            "wait_ratio_cc_plus_cw": None if wait_sum is None else round(wait_sum, 6),
            "wait_cc": None if wait_cc is None else round(wait_cc, 6),
            "wait_cw": None if wait_cw is None else round(wait_cw, 6),
            "end_class_sum": tag_sum, "end_class_cc": tag_cc, "end_class_cw": tag_cw,
            "wait_note": (
                "wait_cc/cw = blocked cycles per successful injection; "
                "wait_ratio_cc_plus_cw is (cc+cw)/succ, a ratio, not cycles"
            ),
            # kept for compact() / older tables
            "mean_wait_cyc": 0.0 if wait_sum is None else round(wait_sum, 6),
        })

    def make_gradients(direction):
        """direction: cc | cw | sum"""
        rings = {}
        wait_key = {"cc": "wait_cc", "cw": "wait_cw", "sum": "wait_ratio_cc_plus_cw"}[direction]
        tag_key = {"cc": "end_class_cc", "cw": "end_class_cw", "sum": "end_class_sum"}[direction]
        for r in rows:
            half = r.get("dio_half") or r["role"]
            key = (half, r["die"], r["die_kind"], r["ring"], r["channel_name"])
            rings.setdefault(key, []).append(r)
        grads = []
        for (role, die, dkind, ring, ch), seq in sorted(rings.items()):
            seq = sorted(seq, key=lambda x: x["cs"])  # physical CS order
            waits = [x[wait_key] for x in seq]
            tags = [x[tag_key] for x in seq]
            cs_ids = [x["cs"] for x in seq]
            finite = [(c, w) for c, w in zip(cs_ids, waits) if w is not None]
            first = waits[0] if waits else None
            last = waits[-1] if waits else None
            first_tag = tags[0] if tags else None
            last_tag = tags[-1] if tags else None
            if first_tag == "inf" or last_tag == "inf":
                end = "inf"
                ratio = math.inf
            elif first_tag == "zero_over_zero" and last_tag == "zero_over_zero":
                end = "zero_over_zero"
                ratio = None
            elif first is not None and last is not None:
                end = "finite"
                ratio = (last / first) if first > 0 else (math.inf if last > 0 else 0.0)
            else:
                end = first_tag or last_tag or "finite"
                ratio = None
            finite_waits = [w for w in waits if w is not None]
            slope = lin_slope([c for c, _ in finite], [w for _, w in finite]) if len(finite) >= 2 else None
            second = percentile(finite_waits, 99) if finite_waits else None
            grads.append({
                "role": role, "die": die, "die_kind": dkind,
                "ring": ring, "channel": ch,
                "direction": direction,
                "cs_order": cs_ids,
                "wait": waits,
                "first_cs": cs_ids[0] if cs_ids else None,
                "last_cs": cs_ids[-1] if cs_ids else None,
                "first_wait": first,
                "last_wait": last,
                "end_class": end,
                "last_over_first": (
                    None if ratio is None else
                    (None if ratio == math.inf else round(ratio, 6))
                ),
                "last_over_first_inf": ratio == math.inf,
                "slope_wait_per_cs": None if slope is None else round(slope, 6),
                "cs_mean_second_largest": second,
                "note": (
                    "cs_mean_second_largest = 2nd-largest CS mean "
                    "(n=10 → index 8); not a per-attempt p99"
                ),
            })
        return grads

    gradients = (
        make_gradients("cc") + make_gradients("cw") + make_gradients("sum")
    )

    summary = {
        "run_dir": str(run_dir),
        "source": "C/out/core_ring_counts.csv; CS from manyring / aic_map",
        "wait_definition": (
            "wait_cc/cw = m_inputFailCntList[local][dir] / m_niInputCnt "
            "(blocked cycles per successful injection). "
            "wait_ratio_cc_plus_cw = (cc+cw)/succ is a ratio, not cycles."
        ),
        "worst_node": worst_node(run_dir),
        "gradients": gradients,
        "rows": rows,
        "fc_blocked_total": sum(r["fc_blocked"] for r in rows),
    }

    if write:
        out = run_dir / "C" / "out"
        out.mkdir(parents=True, exist_ok=True)
        csv_path = out / "inject_wait_by_cs.csv"
        fields = [
            "role", "die", "die_kind", "dio_half", "ring", "cs", "channel", "channel_name",
            "inject_succ", "inject_fail", "inject_fail_cc", "inject_fail_cw",
            "inject_attempt", "fc_blocked",
            "wait_cc", "wait_cw", "wait_ratio_cc_plus_cw",
            "end_class_cc", "end_class_cw", "end_class_sum",
            "wait_note", "mean_wait_cyc",
        ]
        with csv_path.open("w", newline="") as fh:
            w = csv.DictWriter(fh, fieldnames=fields, extrasaction="ignore")
            w.writeheader()
            w.writerows(rows)
        (out / "inject_wait_gradient.json").write_text(
            json.dumps({k: summary[k] for k in (
                "run_dir", "source", "wait_definition", "worst_node",
                "fc_blocked_total", "gradients")},
                       indent=2) + "\n")
        rings = {}
        for r in rows:
            if r["role"] != "aic":
                continue
            rings.setdefault((r["die"], r["ring"], r["channel_name"]), []).append(r)
        write_svg(out / "inject_wait_by_ring.svg", rings)
        summary["csv"] = str(csv_path)
        summary["svg"] = str(out / "inject_wait_by_ring.svg")
    return summary


def write_svg(path: Path, rings: dict):
    """One polyline per (die, ring, req/dat) without matplotlib."""
    wanted = [(k, v) for k, v in sorted(rings.items()) if k[2] in ("req", "dat")]
    if not wanted:
        path.write_text("<svg xmlns='http://www.w3.org/2000/svg'/>\n")
        return
    width, row_h, left, top = 720, 90, 50, 24
    height = top + row_h * len(wanted) + 20
    parts = [f"<svg xmlns='http://www.w3.org/2000/svg' width='{width}' height='{height}'>",
             "<style>text{font:11px sans-serif;fill:#222} .ax{stroke:#999;stroke-width:1}</style>"]
    for i, ((die, ring, ch), seq) in enumerate(wanted):
        seq = sorted(seq, key=lambda x: x["cs"])
        ys = [x.get("mean_wait_cyc") or x.get("wait_ratio_cc_plus_cw") or 0 for x in seq]
        xs = [x["cs"] for x in seq]
        y0 = top + i * row_h
        ymax = max(ys) if ys and max(ys) > 0 else 1.0
        xmin, xmax = (min(xs), max(xs)) if xs else (0, 1)
        def px(cs):
            if xmax == xmin:
                return left + 300
            return left + (cs - xmin) / (xmax - xmin) * 600
        def py(w):
            return y0 + 60 - (w / ymax) * 50
        parts.append(f"<text x='8' y='{y0 + 12}'>die{die} ring{ring} {ch}</text>")
        parts.append(f"<line class='ax' x1='{left}' y1='{y0+60}' x2='{left+600}' y2='{y0+60}'/>")
        pts = " ".join(f"{px(c):.1f},{py(w):.1f}" for c, w in zip(xs, ys))
        if pts:
            parts.append(f"<polyline fill='none' stroke='#1f4e79' stroke-width='1.5' points='{pts}'/>")
        for c, w in zip(xs, ys):
            parts.append(f"<circle cx='{px(c):.1f}' cy='{py(w):.1f}' r='2.2' fill='#1f4e79'/>")
            parts.append(f"<text x='{px(c):.1f}' y='{y0+74}' text-anchor='middle'>{c}</text>")
        parts.append(f"<text x='{left+608}' y='{y0+14}'>max {ymax:.2f} cyc</text>")
    parts.append("</svg>")
    path.write_text("\n".join(parts) + "\n")


def compact(summary: dict) -> dict:
    """Fields generate.py stores on each smoke row."""
    req = [g for g in summary.get("gradients") or []
           if g["channel"] == "req" and g.get("direction") == "sum"
           and g.get("role") == "aic"]
    pick = next((g for g in req if g["die"] in (1, 2) and g["ring"] == 0), None)
    if pick is None and req:
        pick = req[0]
    wn = summary.get("worst_node") or {}
    out = {
        "worst_node_rank": wn.get("worst_node_rank"),
        "worst_node_makespan_ns": wn.get("worst_node_makespan_ns"),
        "worst_node_p99_ns": wn.get("worst_node_p99_ns"),
        "inject_wait_note": summary.get("wait_definition"),
        "fc_blocked_total": summary.get("fc_blocked_total"),
    }
    if pick:
        out.update({
            "inject_wait_die": pick["die"],
            "inject_wait_ring": pick["ring"],
            "inject_wait_channel": pick["channel"],
            "inject_wait_first_mean_cyc": pick.get("first_wait"),
            "inject_wait_last_mean_cyc": pick.get("last_wait"),
            "inject_wait_last_over_first": pick.get("last_over_first"),
            "inject_wait_slope_per_cs": pick.get("slope_wait_per_cs"),
            "inject_wait_cs_mean_second_largest": pick.get("cs_mean_second_largest"),
            "inject_wait_cs_order": pick.get("cs_order"),
            "inject_wait_end_class": pick.get("end_class"),
        })
    return out


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run_dirs", nargs="+", type=Path)
    args = parser.parse_args()
    for d in args.run_dirs:
        s = analyze_run(d, write=True)
        print(json.dumps(compact(s), ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
