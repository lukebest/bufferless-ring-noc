#!/usr/bin/env python3
"""6-die (1 bottom + 6 top) v4 matrix -> docs/srcfc_ca_model/v4.json.  Plain python3, no simulation, tolerates partial data.

  python3 docs/srcfc_ca_model/make_v4.py            (env V4_OUT_ROOT / V4_JSON_DIR are test hooks)

Input: out/noc_v4_6die_v4/<label>   (queue of /tmp/deck_plan/v4_run.py; verified-identical finished runs of out/noc_feas6_v4
       are symlinked into it; if a link is missing the feasibility dir of the same config is used as fallback),
       labels  UR/UW: <scene>_<scheme>_s<order seed>     HR/HW: <scene>_<pattern>_<scheme>_s<inject seed>
       patterns f25n6 (mild incast), f50n6 (current hotspot), f50n2 (severe incast).
A run counts only if C/summary.json exists, no abort_note, traffic.done == traffic.expected_txns == 23040 and
traffic.bytes == TOTAL_BYTES (23040*512), and run.json (when present) says top_dies 6 / real sources / 128 B bottom flit.
Makespan = phase_summary.csv row 0 makespan_ns.  Bounds (ns, equal for 6 and 12 dies) from the v4 plan table.
Paired % = (sum(cfg)/sum(ref) - 1)*100 over the seeds both have (as make_data_v3.paired); `n` is the number of finished
seeds, missing cells/seeds are reported (mean/pct null when nothing is paired), never dropped.
Section `crosscheck_12die` reads robust_v3.json (12-die, four basic ops, off / srcfc / rec = dstwin12 / la16 reads) and is
never mixed into the 6-die tables.
"""
import csv
import datetime
import json
import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
sys.path.insert(0, str(HERE))
import make_data_v3 as m3  # noqa: E402  (paired, stat_block helpers)

OUT = Path(os.environ.get("V4_OUT_ROOT", REPO / "out"))
JSON_DIR = Path(os.environ.get("V4_JSON_DIR", HERE))
RUN_ROOT = OUT / "noc_v4_6die_v4"
FEAS_ROOT = OUT / "noc_feas6_v4"
TOTAL_BYTES = 23040 * 512
EXPECTED_TXNS = 23040
TOP_DIES = 6

# scene id -> (scenario, pattern tag or None, bound ns, binding stage, expected seeds)
SCENES = {
    "UR": ("uniform_read", None, 3072, "Mux link", [0, 1, 2]),
    "UW": ("uniform_write", None, 3072, "Mux link", [0, 1, 2]),
    "HR1": ("hotspot_read", "f25n6", 8448, "Mux link", [1, 2, 3]),
    "HR2": ("hotspot_read", "f50n6", 13824, "Mux link", [1, 2, 3]),
    "HR3": ("hotspot_read", "f50n2", 22467, "HA 134 B/ns", [1, 2, 3]),
    "HW1": ("hotspot_write", "f25n6", 8448, "Mux link", [1, 2]),
    "HW2": ("hotspot_write", "f50n6", 13824, "Mux link", [1, 2]),
    "HW3": ("hotspot_write", "f50n2", 22467, "HA 134 B/ns", [1, 2]),
}
EXTRA_SEEDS = {"HR2": {"off": [4, 5, 6], "srcfc": [4, 5, 6]}}   # off and srcfc get HR2 seeds 1..6
SCHEMES = ["off", "srcfc", "srcfc_rA", "srcfc_rB", "srcfc_w8", "srcfc_w12", "srcfc_w16", "dstwin12",
           "etag_fc", "itag_age", "itag_deficit"]
RATE = {"srcfc": 112, "srcfc_rA": 64, "srcfc_rB": 120}   # top-die ring flowCtrl_Static_Rate (/128 tokens per cycle)
OLD_NAME = {"dstwin12": "rec"}                            # feasibility label of the identical config
FALLBACK_OK = {"off", "srcfc", "dstwin12"}
LEVEL = {"off": None, "srcfc": "ref", "srcfc_rA": "L0", "srcfc_rB": "L0", "srcfc_w8": "L1", "srcfc_w12": "L1",
         "srcfc_w16": "L1", "dstwin12": "L2", "etag_fc": "L2", "itag_age": "L2", "itag_deficit": "L2"}
LEVEL_TEXT = {"ref": "existing srcfc (reference)", "L0": "parameter only", "L1": "srcfc + 8 counters/core + compare at issue",
              "L2": "different mechanism"}
DESC = {"off": "no control", "srcfc": "srcfc (ring flowCtrl rate 112/128)",
        "srcfc_rA": "srcfc, flowCtrl rate 64/128 (stronger throttle)",
        "srcfc_rB": "srcfc, flowCtrl rate 120/128 (weaker throttle)",
        "srcfc_w8": "srcfc + read window 8 per (core, 3DIO link), port 1, no lookahead",
        "srcfc_w12": "srcfc + read window 12", "srcfc_w16": "srcfc + read window 16",
        "dstwin12": "off + read window 12 per link, port 1 (replaces srcfc)",
        "etag_fc": "e-tag flow control", "itag_age": "i-tag age policy", "itag_deficit": "i-tag deficit policy"}


def area_table():
    d3 = json.loads((HERE / "data_v3.json").read_text())["area"]
    a = {"off": 1.0, "srcfc": d3["srcfc"], "srcfc_rA": d3["srcfc"], "srcfc_rB": d3["srcfc"],
         "etag_fc": d3["etag_fc"], "itag_age": d3["itag_age"], "itag_deficit": d3["itag_deficit"],
         "dstwin12": m3.dw_area(12)}
    for w in (8, 12, 16):
        a[f"srcfc_w{w}"] = round(d3["srcfc"] + (m3.dw_area(w) - 1), 6)
    return a


def label(scenario, tag, scheme, seed):
    return f"{scenario}_{scheme}_s{seed}" if tag is None else f"{scenario}_{tag}_{scheme}_s{seed}"


def old_label(scenario, tag, scheme, seed):
    """feasibility-batch label of the identical config (None if it cannot exist)"""
    if scheme not in FALLBACK_OK or tag not in (None, "f50n6", "f25n6", "f50n2"):
        return None
    name = OLD_NAME.get(scheme, scheme)
    if tag in (None, "f50n6"):
        return f"{scenario}_{name}_s{seed}"
    return f"{scenario}_{tag}_{name}_s{seed}"


def read_run(d):
    """-> (status, makespan, detail); status ok | missing | not_finished | incomplete | bad_config | error"""
    d = Path(d)
    if not d.is_dir():
        return "missing", None, ""
    try:
        sj = d / "C" / "summary.json"
        if not sj.exists():
            return "not_finished", None, ""
        j = json.loads(sj.read_text())
        tr = j.get("traffic") or {}
        rows = []
        ps = d / "C" / "out" / "phase_summary.csv"
        if ps.exists():
            rows = list(csv.DictReader(open(ps)))
        if j.get("abort_note") or tr.get("done") is None or tr.get("done") != tr.get("expected_txns") or not rows:
            return "incomplete", None, f"done={tr.get('done')}/{tr.get('expected_txns')} abort={j.get('abort_note')!r}"
        bad = []
        if tr.get("expected_txns") != EXPECTED_TXNS:
            bad.append(f"expected_txns={tr.get('expected_txns')}")
        if tr.get("bytes") is not None and tr.get("bytes") != TOTAL_BYTES:
            bad.append(f"bytes={tr.get('bytes')}")
        rj = d / "run.json"
        if rj.exists():
            m = json.loads(rj.read_text())
            for k, v in {"top_dies": TOP_DIES, "bottom_flit_bytes": 128, "bottom_latency_source": "real",
                         "top_source": "real"}.items():
                if k in m and m[k] != v:
                    bad.append(f"{k}={m[k]}")
        if bad:
            return "bad_config", None, ",".join(bad)
        return "ok", float(rows[0]["makespan_ns"]), ""
    except Exception as e:  # being written
        return "error", None, f"{type(e).__name__}: {e}"


def load_cell(scenario, tag, scheme, seeds):
    samples, sources, issues = {}, {}, []
    for seed in seeds:
        cands = [(RUN_ROOT / label(scenario, tag, scheme, seed), "v4")]
        ol = old_label(scenario, tag, scheme, seed)
        if ol:
            cands.append((FEAS_ROOT / ol, "feas"))
        got = None
        for d, src in cands:
            st, ms, det = read_run(d)
            if st == "ok":
                got = (ms, d, src)
                break
            if st not in ("missing",) and not (src == "v4" and st == "not_finished" and len(cands) > 1):
                issues.append({"seed": seed, "dir": str(d.relative_to(OUT)), "status": st, "detail": det})
                break
        if got:
            samples[seed] = got[0]
            sources[str(seed)] = str(got[1].relative_to(OUT))
        elif not any(i["seed"] == seed for i in issues):
            issues.append({"seed": seed, "dir": str((RUN_ROOT / label(scenario, tag, scheme, seed)).relative_to(OUT)),
                           "status": "missing", "detail": ""})
    return samples, sources, issues


def pct_block(cfg, ref, name):
    p = m3.paired(cfg, ref, name, "same seed")
    return {"ref": name, "n": p["n"], "seeds": p["seeds"], "mean_pct": p["mean_pct"], "worst_pct": p["worst_pct"],
            "best_pct": p["best_pct"], "per_seed_pct": p["per_seed_pct"]}


def crosscheck_12die():
    path = JSON_DIR / "robust_v3.json"
    if not path.exists():
        return {"available": False}
    r = json.loads(path.read_text())
    pick = {"off": "off", "srcfc": "srcfc", "dstwin12": "rec", "la16_read": "la16"}
    out = {"note": "12-die system (12 top + 2 bottom dies) from robust_v3.json; separate from the 6-die tables "
                   "(6-die makespan <= 12-die makespan: 6-die = bottom-0 half). rec = off + read window 12 port 1 "
                   "(= dstwin12); la16 = window 16 + lookahead 16 port 1 (read scenes only; on write scenes it equals offp1/off).",
           "scenes": {}, "source": "docs/srcfc_ca_model/robust_v3.json", "available": True}
    for sc_id, sc in (("UR", "uniform_read"), ("UW", "uniform_write"), ("HR", "hotspot_read"), ("HW", "hotspot_write")):
        blk = r["four_ops"][sc]
        cell = {"bound_ns": blk.get("bound_ns"), "hotspot": "f50n6 (hotspot_frac 0.5, 6 hot HAs per bottom die)"
                if sc.startswith("hotspot") else None, "schemes": {}}
        for k, src in pick.items():
            b = blk["schemes"].get(src)
            if not b:
                cell["schemes"][k] = None
                continue
            cell["schemes"][k] = {
                "source_key": src, "seeds": b["seeds"], "n": b["n"], "mean": b["mean"],
                "mean_over_bound": b.get("mean_over_bound"),
                "vs_off_mean_pct": (b.get("vs_off") or {}).get("mean_pct"), "vs_off_ref": (b.get("vs_off") or {}).get("ref"),
                "vs_srcfc_mean_pct": (b.get("vs_srcfc") or {}).get("mean_pct"),
                "vs_srcfc_ref": (b.get("vs_srcfc") or {}).get("ref"),
                "vs_off_per_seed_pct": (b.get("vs_off") or {}).get("per_seed_pct")}
        out["scenes"][sc_id] = cell
    return out


def main():
    area = area_table()
    cells, completeness = {}, {"expected_cells": 0, "ok_cells": 0, "expected_runs": 0, "ok_runs": 0, "issues": [],
                               "by_scene": {}}
    for sid, (scenario, tag, bound, stage, seeds0) in SCENES.items():
        cells[sid] = {}
        for scheme in SCHEMES:
            seeds = seeds0 + EXTRA_SEEDS.get(sid, {}).get(scheme, [])
            samples, sources, issues = load_cell(scenario, tag, scheme, seeds)
            st = m3.stat_block(samples)
            cells[sid][scheme] = dict(
                st, expected_seeds=seeds, missing_seeds=[s for s in seeds if s not in samples], sources=sources,
                mean_over_bound=(st["mean"] / bound if st["mean"] is not None else None),
                per_seed_over_bound={str(s): samples[s] / bound for s in sorted(samples)},
                complete=len(samples) == len(seeds), issues=issues)
            completeness["expected_cells"] += 1
            completeness["ok_cells"] += int(len(samples) == len(seeds))
            completeness["expected_runs"] += len(seeds)
            completeness["ok_runs"] += len(samples)
            bs = completeness["by_scene"].setdefault(sid, {"expected_runs": 0, "ok_runs": 0})
            bs["expected_runs"] += len(seeds)
            bs["ok_runs"] += len(samples)
            for i in issues:
                if i["status"] != "missing" and i["status"] != "not_finished":
                    completeness["issues"].append({"scene": sid, "scheme": scheme, **i})
        # paired statistics need the raw samples of off / srcfc
        off = {int(k): v for k, v in cells[sid]["off"]["seeds"].items()}
        sfc = {int(k): v for k, v in cells[sid]["srcfc"]["seeds"].items()}
        for scheme in SCHEMES:
            c = cells[sid][scheme]
            smp = {int(k): v for k, v in c["seeds"].items()}
            c["vs_off"] = pct_block(smp, off, "off")
            c["vs_srcfc"] = pct_block(smp, sfc, "srcfc")
    schemes = {}
    for scheme in SCHEMES:
        hr = [cells[s][scheme]["vs_off"]["mean_pct"] for s in ("HR1", "HR2", "HR3")]
        hr_ok = [x for x in hr if x is not None]
        vs_s = {s: cells[s][scheme]["vs_srcfc"]["mean_pct"] for s in SCENES}
        known = {s: x for s, x in vs_s.items() if x is not None}
        worst = max(known.items(), key=lambda kv: kv[1]) if known else (None, None)
        schemes[scheme] = {
            "description": DESC[scheme], "area": area[scheme], "area_vs_srcfc": round(area[scheme] - area["srcfc"], 6),
            "change_level": LEVEL[scheme], "change_text": LEVEL_TEXT.get(LEVEL[scheme]),
            "flowctrl_rate_128": RATE.get(scheme),
            "hr_gain_vs_off_pct": {"HR1": hr[0], "HR2": hr[1], "HR3": hr[2],
                                   "mean": (sum(hr_ok) / len(hr_ok) if hr_ok else None), "n_scenes": len(hr_ok)},
            "worst_scene_vs_srcfc": {"scene": worst[0], "pct": worst[1]},
            "scene_vs_srcfc_pct": vs_s,
            "scene_vs_off_pct": {s: cells[s][scheme]["vs_off"]["mean_pct"] for s in SCENES},
            "complete_cells": sum(int(cells[s][scheme]["complete"]) for s in SCENES)}
    completeness["complete"] = completeness["ok_runs"] == completeness["expected_runs"]
    doc = {
        "generated": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"),
        "system": {"top_dies": TOP_DIES, "bottom_dies": 1, "txns": EXPECTED_TXNS, "total_bytes": TOTAL_BYTES,
                   "note": "6 top dies + bottom 0; closed loop, die-threads 1; ratios only comparable within 6-die"},
        "scenes": {s: {"scenario": v[0], "pattern": v[1], "bound_ns": v[2], "binding_stage": v[3],
                       "expected_seeds": v[4], "extra_seeds": EXTRA_SEEDS.get(s, {})} for s, v in SCENES.items()},
        "scene_order": list(SCENES), "scheme_order": SCHEMES,
        "pattern_defs": {"f25n6": "hotspot_frac 0.25, 6 hot HAs (mild incast)", "f50n6": "hotspot_frac 0.5, 6 hot HAs (current)",
                         "f50n2": "hotspot_frac 0.5, 2 hot HAs (severe incast, HA-bound)"},
        "schemes": schemes, "cells": cells, "completeness": completeness,
        "crosscheck_12die": crosscheck_12die(),
        "sources": {"runs": "out/noc_v4_6die_v4 (+ out/noc_feas6_v4 fallback for identical off/srcfc/dstwin12 cells)",
                    "area": "data_v3.json area (srcfc, etag_fc, itag_*) + make_data_v3.dw_area (window part)"},
    }
    JSON_DIR.mkdir(parents=True, exist_ok=True)
    (JSON_DIR / "v4.json").write_text(json.dumps(doc, indent=1) + "\n")
    c = completeness
    print(f"v4.json: {c['ok_runs']}/{c['expected_runs']} runs, {c['ok_cells']}/{c['expected_cells']} cells complete, "
          f"{len(c['issues'])} issues -> {JSON_DIR / 'v4.json'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
