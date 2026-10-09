#!/usr/bin/env python3
"""Per-CS injection-wait gradient from existing soc_sim dumps.

Does not instrument the locked ring model. Wait cycles are the library
counters already written to C/out/core_ring_counts.csv:

    inject_fail  = TCsHighWay m_inputFailCntList (cycle × direction events)
    inject_succ  = TCsHighWay m_niInputCnt
    mean_wait    = inject_fail / inject_succ   (cycles of blocked inject per success)

Individual-attempt p99 is not in the dump; p99 here is the 99th percentile
of per-CS mean_wait values on that ring (a CS-mean p99, labeled as such).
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
    """port_raw -> (ring, cs) from ConnectDev AIC/HA lines."""
    out = {}
    if not path.exists():
        return out
    for line in path.read_text().splitlines():
        parts = line.split()
        if len(parts) < 6 or parts[0] != "ConnectDev":
            continue
        if parts[1] not in ("AIC", "HA"):
            continue
        try:
            port = int(parts[2], 0)
            ring = int(parts[3], 0)
            cs = int(parts[4], 0)
        except ValueError:
            continue
        out[port] = (ring, cs)
    return out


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


def analyze_run(run_dir: Path, write=True) -> dict:
    run_dir = Path(run_dir)
    top_map = parse_manyring(
        run_dir / "config" / "parameter_AI_top" / "ring_cfg" / "manyring.csv")
    # Fallback to the hardcoded AIC map if config was cleaned.
    port_cs = dict(top_map)
    for raw, cs in AIC_CS_RING0.items():
        port_cs.setdefault(raw, (0 if raw % 2 == 0 else 1, cs))

    # key: (die, ring, cs, channel) -> succ/fail
    agg = defaultdict(lambda: {"inject_succ": 0, "inject_fail": 0,
                               "inject_attempt": 0, "fc_blocked": 0})
    for row in load_core_rows(run_dir):
        if row.get("role") != "aic":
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
        mapped = port_cs.get(raw)
        cs = mapped[1] if mapped else raw
        cell = agg[(die, ring, cs, ch)]
        cell["inject_succ"] += succ
        cell["inject_fail"] += fail
        cell["inject_attempt"] += att
        cell["fc_blocked"] += fcb

    rows = []
    for (die, ring, cs, ch), v in sorted(agg.items()):
        succ = v["inject_succ"]
        fail = v["inject_fail"]
        mean = (fail / succ) if succ else (float(fail) if fail else 0.0)
        rows.append({
            "die": die, "ring": ring, "cs": cs, "channel": ch,
            "channel_name": CHANNEL_NAME.get(ch, str(ch)),
            "inject_succ": succ, "inject_fail": fail,
            "inject_attempt": v["inject_attempt"],
            "fc_blocked": v["fc_blocked"],
            "mean_wait_cyc": round(mean, 6),
        })

    rings = {}
    for r in rows:
        key = (r["die"], r["ring"], r["channel_name"])
        rings.setdefault(key, []).append(r)

    gradients = []
    for (die, ring, ch), seq in sorted(rings.items()):
        seq = sorted(seq, key=lambda x: x["cs"])
        waits = [x["mean_wait_cyc"] for x in seq]
        cs_ids = [x["cs"] for x in seq]
        first = waits[0] if waits else None
        last = waits[-1] if waits else None
        ratio = None
        if first is not None and last is not None:
            ratio = (last / first) if first > 0 else (math.inf if last > 0 else 0.0)
        slope = lin_slope(cs_ids, waits)
        gradients.append({
            "die": die, "ring": ring, "channel": ch,
            "cs_order": cs_ids,
            "mean_wait_cyc": waits,
            "first_cs": cs_ids[0] if cs_ids else None,
            "last_cs": cs_ids[-1] if cs_ids else None,
            "first_mean_wait": first,
            "last_mean_wait": last,
            "last_over_first": None if ratio is None or ratio == math.inf else round(ratio, 6),
            "slope_wait_per_cs": None if slope is None else round(slope, 6),
            "p99_of_cs_means": percentile(waits, 99),
            "note": "p99_of_cs_means is the 99th percentile of per-CS mean waits; not a per-attempt p99",
        })

    summary = {
        "run_dir": str(run_dir),
        "source": "C/out/core_ring_counts.csv inject_fail/inject_succ; CS from manyring / aic_map",
        "wait_definition": "mean_wait_cyc = m_inputFailCntList / m_niInputCnt (library cycle-fail events)",
        "worst_node": worst_node(run_dir),
        "gradients": gradients,
        "rows": rows,
    }

    if write:
        out = run_dir / "C" / "out"
        out.mkdir(parents=True, exist_ok=True)
        csv_path = out / "inject_wait_by_cs.csv"
        with csv_path.open("w", newline="") as fh:
            w = csv.DictWriter(fh, fieldnames=[
                "die", "ring", "cs", "channel", "channel_name",
                "inject_succ", "inject_fail", "inject_attempt", "fc_blocked",
                "mean_wait_cyc",
            ])
            w.writeheader()
            w.writerows(rows)
        (out / "inject_wait_gradient.json").write_text(
            json.dumps({k: summary[k] for k in (
                "run_dir", "source", "wait_definition", "worst_node", "gradients")},
                       indent=2) + "\n")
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
        ys = [x["mean_wait_cyc"] for x in seq]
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
    req = [g for g in summary.get("gradients") or [] if g["channel"] == "req"]
    # Prefer top-die ring 0 req (AIC inject on the first H ring).
    pick = next((g for g in req if g["die"] in (1, 2) and g["ring"] == 0), None)
    if pick is None and req:
        pick = req[0]
    wn = summary.get("worst_node") or {}
    out = {
        "worst_node_rank": wn.get("worst_node_rank"),
        "worst_node_makespan_ns": wn.get("worst_node_makespan_ns"),
        "worst_node_p99_ns": wn.get("worst_node_p99_ns"),
        "inject_wait_note": summary.get("wait_definition"),
    }
    if pick:
        out.update({
            "inject_wait_die": pick["die"],
            "inject_wait_ring": pick["ring"],
            "inject_wait_channel": pick["channel"],
            "inject_wait_first_mean_cyc": pick["first_mean_wait"],
            "inject_wait_last_mean_cyc": pick["last_mean_wait"],
            "inject_wait_last_over_first": pick["last_over_first"],
            "inject_wait_slope_per_cs": pick["slope_wait_per_cs"],
            "inject_wait_p99_of_cs_means": pick["p99_of_cs_means"],
            "inject_wait_cs_order": pick["cs_order"],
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
