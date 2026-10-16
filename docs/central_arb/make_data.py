#!/usr/bin/env python3
"""Aggregate out/central_6t1b/*/C/summary.json into docs/central_arb/data.json."""
import json
import math
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
sys.path.insert(0, str(REPO / "tests/soc_sim"))
from makespan_report import AREA_DENOM, central_area_components  # noqa: E402

RUN = Path(sys.argv[1]) if len(sys.argv) > 1 else REPO / "out/central_6t1b"
SAT_RATIO = 0.97          # goodput / offered at or above this = not saturated
LINK_CAP = 48 * 80.0      # B/ns, one direction of all 3DIO links


def area_of(scheme, meta, summary):
    rows = central_area_components(dict(meta, scheme=scheme), summary)
    bits = sum(v for _, v in rows)
    return 1 + bits / AREA_DENOM, [{"term": n, "bits": v} for n, v in rows]


def load_runs(run_dir):
    rows = []
    for child in sorted(run_dir.iterdir()):
        sp = child / "C" / "summary.json"
        rp = child / "run.json"
        if not sp.exists() or not rp.exists():
            continue
        s = json.loads(sp.read_text())
        meta = json.loads(rp.read_text())
        if s.get("abort_note"):
            print("skip aborted:", child.name, s["abort_note"])
            continue
        t = s.get("traffic") or {}
        c = s.get("central") or {}
        ct = s.get("central_traffic") or {}
        off = float(s.get("offered_rate") or 0)
        gp = float(s.get("goodput") or 0)
        rows.append({
            "label": child.name, "set": meta.get("set"), "scheme": meta.get("scheme"),
            "variant": meta.get("variant"), "op": s.get("op"), "prob": s.get("inject_prob"),
            "ticks": s.get("ticks"), "offered": off, "goodput": gp,
            "ratio": gp / off if off > 0 else None,
            "lat": float(s.get("avg_latency") or 0), "p50": s.get("lat_p50"), "p99": s.get("lat_p99"),
            "lat_n": s.get("lat_n"),
            "accepted": t.get("accepted"), "done": t.get("done"), "blocked": t.get("blocked"),
            "q_dropped": ct.get("q_dropped"), "send_blocked": ct.get("send_blocked"),
            "violations": c.get("violations"), "wait_mean": c.get("wait_mean_ns"),
            "wait_p50": c.get("wait_p50_ns"), "wait_p99": c.get("wait_p99_ns"),
            "req_msgs": c.get("req_msgs"), "grant_msgs": c.get("grant_msgs"),
            "done_msgs": c.get("done_msgs"), "rate_updates": c.get("rate_updates"),
            "max_link_inflight": c.get("max_link_inflight"), "max_ha_inflight": c.get("max_ha_inflight"),
            "rtt_ns": c.get("rtt_ns"), "central": c, "_summary": s, "_meta": meta,
        })
    return rows


def curve(rows, scheme, op):
    pts = [r for r in rows if r["set"] == "main" and r["scheme"] == scheme and r["op"] == op]
    return sorted(pts, key=lambda r: r["prob"])


def knee(pts):
    """Highest offered load that is still served (goodput/offered >= SAT_RATIO)."""
    ok = [p for p in pts if p["ratio"] is not None and p["ratio"] >= SAT_RATIO]
    return max(ok, key=lambda p: p["offered"]) if ok else None


def main():
    rows = load_runs(RUN)
    schemes = ["none", "dbid", "itag_age", "ca_credit", "ca_gislip", "ca_rate"]
    out = {"run": str(RUN), "sat_ratio": SAT_RATIO, "link_cap": LINK_CAP, "schemes": schemes,
           "main": {}, "summary": {}, "pareto": [], "rtt": [], "area": {}, "checks": {}}
    for scheme in schemes:
        for op in ("read", "write"):
            pts = curve(rows, scheme, op)
            if not pts:
                continue
            out["main"][f"{scheme}/{op}"] = [
                {k: p[k] for k in ("prob", "offered", "goodput", "ratio", "lat", "p50", "p99",
                                    "q_dropped", "wait_mean", "wait_p99", "blocked", "lat_n",
                                    "req_msgs", "grant_msgs", "done_msgs", "rate_updates",
                                    "max_link_inflight", "max_ha_inflight")}
                for p in pts]
            peak = max(pts, key=lambda p: p["goodput"])
            kn = knee(pts)
            out["summary"][f"{scheme}/{op}"] = {
                "peak_goodput": peak["goodput"], "peak_at": peak["prob"],
                "knee_offered": kn["offered"] if kn else 0.0,
                "knee_goodput": kn["goodput"] if kn else 0.0,
                "knee_prob": kn["prob"] if kn else None,
            }
    # area for the main schemes
    for scheme in schemes:
        sample = next((r for r in rows if r["set"] == "main" and r["scheme"] == scheme), None)
        meta = sample["_meta"] if sample else {"scheme": scheme}
        summ = sample["_summary"] if sample else {}
        a, parts = area_of(scheme, meta, summ)
        out["area"][scheme] = {"area": a, "parts": parts}
    # pareto variants (+ the three defaults and the baselines at the same load)
    pareto = [r for r in rows if r["set"] == "pareto"]
    for r in pareto:
        a, parts = area_of(r["scheme"], r["_meta"], r["_summary"])
        out["pareto"].append({"variant": r["variant"], "scheme": r["scheme"], "op": r["op"],
                              "prob": r["prob"], "goodput": r["goodput"], "offered": r["offered"],
                              "p50": r["p50"], "p99": r["p99"], "lat": r["lat"],
                              "area": a, "parts": parts, "violations": r["violations"]})
    # rtt sensitivity
    for r in rows:
        if r["set"] == "rtt":
            out["rtt"].append({"scheme": r["scheme"], "op": r["op"], "rtt": r["rtt_ns"], "prob": r["prob"],
                               "goodput": r["goodput"], "lat": r["lat"], "p50": r["p50"], "p99": r["p99"]})
    # self checks
    ca_rows = [r for r in rows if (r["scheme"] or "").startswith("ca_")]
    out["checks"] = {
        "n_runs": len(rows),
        "n_central": len(ca_rows),
        "violations_total": sum(int(r["violations"] or 0) for r in ca_rows),
        "max_link_inflight": max([int(r["max_link_inflight"] or 0) for r in ca_rows] or [0]),
        "max_ha_inflight": max([int(r["max_ha_inflight"] or 0) for r in ca_rows] or [0]),
        "q_dropped_total": sum(int(r["q_dropped"] or 0) for r in ca_rows),
        "low_load": [{"label": r["label"], "accepted": r["accepted"], "done": r["done"]}
                     for r in rows if r["set"] == "main" and r["prob"] is not None
                     and r["prob"] <= 1 / 32 + 1e-9],
    }
    for r in rows:
        r.pop("_summary", None)
        r.pop("_meta", None)
    (HERE / "data.json").write_text(json.dumps(out, indent=1, default=lambda o: None) + "\n")
    print("wrote", HERE / "data.json", len(rows), "runs")


if __name__ == "__main__":
    main()
