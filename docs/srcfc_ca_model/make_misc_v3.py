#!/usr/bin/env python3
"""Load curves, window sweeps, deployment-scope studies of the v3 data -> four json files (partial data is fine).

  python3 docs/srcfc_ca_model/make_misc_v3.py      (re-runnable; run again as the still-running batches finish)

Outputs (docs/srcfc_ca_model/), inputs only out/*_v3 (+ seed-0 numbers via make_data_v3.py = noc_pareto4_v3 / noc_coll_dw_v3):
  load_curve_v3.json     out/noc_load_curve_hw_v3 (open loop, 200000 cycles, 4 patterns x 10 probabilities 1/512..1).
                         curves[pattern][op] = [[offered_rate, goodput, avg_latency], ...] in probability order, exactly the
                         tuples make_figs.load_curves() builds from summary.json, but only for finished points
                         (summary.json present, no abort_note, run.json open_loop and inject_prob == p); points[...] holds the
                         full records, missing lists the others. NOTE open-loop runs never reach done == expected_txns, so
                         completeness = finished summary + no abort + ticks == 200000.
  dstwin_sweep_v3.json   out/noc_dstwin_v3 (W 2,4,8), noc_dstwin2_v3 (W 12,16,32), noc_dstwin3_v3 (UR/UW W 10,14,20,24; HR/HW
                         W 10): 4 ops, base off, port 0, seed 0 (order_seed 0 / inject_seed 1). scenes[scene] = {key: {makespan,
                         dst_win_read, dst_win_write, dst_win_port, dir}} with key off, srcfc (noc_pareto4_v3), off_dw<W> (the
                         old cc_dstwin key convention; W is the read window for *_read, write window for *_write) and, as
                         port-1 seed-0 points from noc_robust_v3, offp1, rec (W12), la16 (W16 L16), la16_64 (W16 L64).
                         w_sweep[scene].off_dw = [[W, makespan], ...]. Multi-seed window tables of the old 'param' slide
                         (off_dw10/off_dwp8/..., docs/cc_dstwin robust) cannot be rebuilt: v3 only has multi-seed for
                         off/srcfc/offp1/srcfcp1/rec/la16/la16_64 (see robust_v3.json).
  scope_v3.json          out/noc_itag_scope_v3 (itag_age: hotspot_read allgather alltoall; itag_deficit: hotspot_read;
                         deployment top / bottom), schema of scope_raw.json: rows [{scheme, scene, label, off, all, top, bottom}],
                         complete, keep, area, hw. 'off'/'all' = seed-0 v3 makespans (the *_c32 rows no longer exist).
  etag_scope_v3.json     out/noc_etag_scope_v3 (etag_fc top on 11 scenes, bottom on hotspot_read / allgather), schema of
                         etag_scope_raw.json: rows [{scene,label,off,all,top,bottom}], complete, stats {all, top}, area,
                         conclusion (text recomputed for the number of scenes available). stats cover only finished rows (n recorded).
Metric/definitions as make_data_v3.py. A run counts only if done == expected_txns and no abort_note (closed-loop runs).
Every missing/unfinished run is printed and stored under 'missing' (status missing | not_finished = queued/running | incomplete).
The uarch part of data_v3.json is produced by make_data_v3.py (its status is echoed here).
Area constants (HW_TOP, HW_BOT, BITS, NI_TOP, NI_BOT) are the model constants of the old make_scope.py / make_etag_scope.py.
"""
import math
import sys

from make_data_v3 import (BOUND_NS, ET_BITS, HW_BOT, HW_TOP, IT_BITS, JSON_DIR, NI_BOT, NI_TOP, OPS, OUT, SCENES, SCHEMES, dump, issue, load_uarch, now, read_run, seed0_table)

# ------------------------------------------------------------------ load curves
LC_ROOT = OUT / "noc_load_curve_hw_v3"
PROBS = [1 / 512, 1 / 256, 1 / 128, 1 / 64, 1 / 32, 1 / 16, 1 / 8, 1 / 4, 1 / 2, 1.0]
LC_TICKS = 200000


def load_curve_point(pre, op, p):
    """-> (record or None, status, detail)"""
    name = f"{pre}{op}_p{p:.6g}"
    d = LC_ROOT / name
    if not d.is_dir():
        return None, "missing", ""
    sj = d / "C" / "summary.json"
    if not sj.exists():
        return None, "not_finished", ""
    try:
        import json
        s = json.loads(sj.read_text())
        rj = d / "run.json"
        m = json.loads(rj.read_text()) if rj.exists() else {}
        bad = []
        if s.get("abort_note"):
            bad.append(f"abort_note='{s['abort_note']}'")
        if s.get("ticks") != LC_TICKS:
            bad.append(f"ticks={s.get('ticks')}")
        if m and (not m.get("open_loop") or abs(m.get("inject_prob", -1) - p) > 1e-9):
            bad.append(f"open_loop={m.get('open_loop')} inject_prob={m.get('inject_prob')}")
        for k in ("bottom_flit_bytes", "bottom_latency_source", "top_source", "top_dies"):
            exp = {"bottom_flit_bytes": 128, "bottom_latency_source": "real", "top_source": "real", "top_dies": 12}[k]
            if k in m and m[k] != exp:
                bad.append(f"{k}={m[k]}")
        for k in ("offered_rate", "goodput", "avg_latency"):
            if s.get(k) is None:
                bad.append(f"no {k}")
        if bad:
            return None, "incomplete", ", ".join(bad)
        tr = s.get("traffic") or {}
        return {"p": p, "name": name, "offered_rate": s["offered_rate"], "goodput": s["goodput"],
                "avg_latency": s["avg_latency"], "ticks": s["ticks"], "done": tr.get("done"), "accepted": tr.get("accepted"),
                "dir": f"out/noc_load_curve_hw_v3/{name}"}, "ok", ""
    except Exception as e:
        return None, "error", f"{type(e).__name__}: {e}"


def build_load_curve():
    points, curves, missing, n_ok = {}, {"uniform": {}, "hotspot": {}}, [], 0
    for pre, pat in (("", "uniform"), ("hotspot_", "hotspot")):
        for op in ("read", "write"):
            pts = []
            for p in PROBS:
                rec, st, detail = load_curve_point(pre, op, p)
                if rec:
                    pts.append(rec)
                    n_ok += 1
                else:
                    missing.append({"pattern": pat, "op": op, "p": p, "dir": f"out/noc_load_curve_hw_v3/{pre}{op}_p{p:.6g}",
                                    "status": st, "detail": detail})
            points[f"{pat}_{op}"] = pts
            curves[pat][op] = [[r["offered_rate"], r["goodput"], r["avg_latency"]] for r in pts]
    out = {"generated": now(), "probs": PROBS, "ticks": LC_TICKS, "curves": curves, "points": points,
           "points_found": n_ok, "points_expected": 40, "complete": not missing, "missing": missing,
           "note": "curves[pattern][op] = [[offered_rate, goodput, avg_latency], ...] in make_figs.load_curves() order; unfinished points are omitted (see missing)"}
    print(f"[load_curve] {n_ok}/40 points finished")
    for m in missing:
        print(f"  NOT OK {m['status']:12} {m['dir']} {m['detail']}")
    dump(JSON_DIR / "load_curve_v3.json", out)


# ------------------------------------------------------------------ dstwin sweeps
SWEEPS = [("noc_dstwin_v3", {sc: [2, 4, 8] for sc in OPS}),
          ("noc_dstwin2_v3", {sc: [12, 16, 32] for sc in OPS}),
          ("noc_dstwin3_v3", {"uniform_read": [10, 14, 20, 24], "uniform_write": [10, 14, 20, 24],
                              "hotspot_read": [10], "hotspot_write": [10]})]
SEED0 = {"uniform_read": 0, "uniform_write": 0, "hotspot_read": 1, "hotspot_write": 1}
ROBUST_PORT1 = ["offp1", "rec", "la16", "la16_64"]


def entry(run, extra=None):
    m = run["meta"]
    e = {"makespan": run["makespan"], "dst_win_read": m.get("dst_win_read"), "dst_win_write": m.get("dst_win_write"),
         "dst_win_port": m.get("dst_win_port"), "dst_win_lookahead": m.get("dst_win_lookahead"), "dir": run["dir"]}
    e.update(extra or {})
    return e


def build_dstwin_sweep(seed0_runs):
    scenes, wsweep, missing, n_exp, n_ok, sig = {}, {}, [], 0, 0, []
    for sc in OPS:
        ent = {}
        for k in ("off", "srcfc"):
            r = seed0_runs[(sc, k)]
            if r["status"] == "ok":
                ent[k] = entry(r, {"origin": "noc_pareto4_v3"})
        scenes[sc] = ent
        wsweep[sc] = {"off_dw": []}
    for root, spec in SWEEPS:
        for sc, ws in spec.items():
            for w in ws:
                n_exp += 1
                d = OUT / root / f"{sc}_off_dw{w}"
                r = read_run(d, sc)
                if r["status"] == "ok":
                    m = r["meta"]
                    wk = "dst_win_read" if sc.endswith("read") else "dst_win_write"
                    if m.get(wk) not in (None, w) or m.get("dst_win_port") not in (None, 0) or m.get("dst_win_lookahead") not in (None, 0):
                        sig.append({"dir": r["dir"], "detail": f"{wk}={m.get(wk)} port={m.get('dst_win_port')} la={m.get('dst_win_lookahead')} (want W={w}, port 0, la 0)"})
                        r["status"] = "bad_config"
                if r["status"] == "ok":
                    n_ok += 1
                    scenes[sc][f"off_dw{w}"] = entry(r, {"origin": root, "W": w})
                    wsweep[sc]["off_dw"].append([w, r["makespan"]])
                else:
                    missing.append(issue(r, scene=sc, W=w, kind="sweep"))
    for sc in OPS:
        wsweep[sc]["off_dw"].sort()
        for cfg in ROBUST_PORT1:
            if cfg != "offp1" and sc not in ("uniform_read", "hotspot_read") and cfg != "la16":
                continue      # rec / la16_64 are not scheduled for write scenes
            # la16 on the write scenes: the noc_robust_v3 runs are pre-fix (invalid) -> out/la_wfix (post-fix binary)
            root = "la_wfix" if (cfg == "la16" and sc.endswith("write")) else "noc_robust_v3"
            r = read_run(OUT / root / f"{sc}_{cfg}_s{SEED0[sc]}", sc)
            if r["status"] == "ok":
                scenes[sc][cfg] = entry(r, {"origin": root, "seed": SEED0[sc]})
            elif sc in ("uniform_read", "hotspot_read") or cfg == "la16":
                if not (cfg == "offp1" and sc == "uniform_read"):       # UR offp1 seed 0 was never scheduled
                    missing.append(issue(r, scene=sc, cfg=cfg, kind="port1_seed0"))
    out = {"generated": now(), "ops": OPS, "bound_ns": BOUND_NS, "scenes": scenes, "w_sweep": wsweep,
           "sweep_runs_found": n_ok, "sweep_runs_expected": n_exp,
           "complete": not [m for m in missing if m["kind"] == "sweep"], "missing": missing, "config_signature_issues": sig,
           "notes": ["base off, port 0, seed 0 (order_seed 0 / inject_seed 1); the srcfc-based sweep of the old study was dropped",
                     "key convention of the old docs/cc_dstwin data.json: off_dw<W>; port-1 seed-0 points are keyed by config name (offp1, rec, la16, la16_64)",
                     "uniform_read offp1 seed 0 was not scheduled",
                     "la16 on write scenes comes from out/la_wfix (post write-fix binary); the old noc_robust_v3 la16 write runs are invalid",
                     "multi-seed window tables (old robust{} block) are not reproducible; see robust_v3.json"]}
    print(f"[dstwin sweeps] {n_ok}/{n_exp} sweep runs finished")
    for m in missing:
        print(f"  NOT OK {m['status']:12} {m['dir']} {m['detail']}")
    dump(JSON_DIR / "dstwin_sweep_v3.json", out)


# ------------------------------------------------------------------ itag / etag scope
LABEL = {"uniform_read": "均匀读", "uniform_write": "均匀写", "hotspot_read": "hotspot 读", "hotspot_write": "hotspot 写",
         "broadcast": "broadcast", "gather": "gather", "reduce": "reduce", "allgather": "allgather",
         "allreduce": "allreduce", "alltoall": "alltoall", "allgather_c4": "allgather ×4"}
PICKS = {"itag_age": ("hotspot_read", "allgather", "alltoall"), "itag_deficit": ("hotspot_read",)}


def build_scope(ms):
    rows, missing, keep = [], [], {"itag_age": {"top": 0, "bottom": 0}, "itag_deficit": {"top": 0, "bottom": 0}}
    n_exp = n_ok = 0
    for scheme, scenes in PICKS.items():
        for sc in scenes:
            vals = {}
            for side in ("top", "bottom"):
                n_exp += 1
                r = read_run(OUT / "noc_itag_scope_v3" / f"{sc}_{scheme}_{side}", sc)
                vals[side] = r["makespan"]
                if r["status"] == "ok":
                    n_ok += 1
                else:
                    missing.append(issue(r, scene=sc, scheme=scheme, side=side))
            off, full = ms[sc]["off"], ms[sc][scheme]
            if off is not None and full is not None and off - full > 0:
                for side in ("top", "bottom"):
                    if vals[side] is not None and (off - vals[side]) >= 0.5 * (off - full):
                        keep[scheme][side] += 1
            rows.append({"scheme": scheme, "scene": sc, "label": LABEL[sc], "off": off, "all": full,
                         "top": vals["top"], "bottom": vals["bottom"]})
    area = {s: {"all": 1 + b * (HW_TOP + HW_BOT) / 1e5, "top": 1 + b * HW_TOP / 1e5, "bottom": 1 + b * HW_BOT / 1e5}
            for s, b in IT_BITS.items()}
    out = {"generated": now(), "rows": rows, "complete": not missing, "keep": keep, "area": area,
           "hw": {"top": HW_TOP, "bottom": HW_BOT}, "runs_found": n_ok, "runs_expected": n_exp, "missing": missing,
           "note": "keep = rows where the partial deployment retains >= 50% of the full-deployment gain; counted over rows with data only"}
    print(f"[itag_scope] {n_ok}/{n_exp} runs finished")
    for m in missing:
        print(f"  NOT OK {m['status']:12} {m['dir']} {m['detail']}")
    dump(JSON_DIR / "scope_v3.json", out)


def build_etag_scope(ms):
    rows, missing, n_exp, n_ok = [], [], 0, 0
    for sc in SCENES:
        vals = {}
        for side in ("top", "bottom"):
            if side == "bottom" and sc not in ("hotspot_read", "allgather"):
                vals[side] = None
                continue
            n_exp += 1
            r = read_run(OUT / "noc_etag_scope_v3" / f"{sc}_etag_fc_{side}", sc)
            vals[side] = r["makespan"]
            if r["status"] == "ok":
                n_ok += 1
            else:
                missing.append(issue(r, scene=sc, side=side))
        rows.append({"scene": sc, "label": LABEL[sc], "off": ms[sc]["off"], "all": ms[sc]["etag_fc"],
                     "top": vals["top"], "bottom": vals["bottom"]})
    stats = {}
    for key in ("all", "top"):
        r = [row[key] / row["off"] for row in rows if row[key] and row["off"]]
        if r:
            stats[key] = {"n": len(r), "worst": max(r) - 1, "best": min(r) - 1,
                          "geomean": math.exp(sum(map(math.log, r)) / len(r)) - 1,
                          "wins": sum(v < 0.9995 for v in r), "losses": sum(v > 1.0005 for v in r)}
        else:
            stats[key] = {"n": 0}
    area = {"all": 1 + ET_BITS * (NI_TOP + NI_BOT) / 1e5, "top": 1 + ET_BITS * NI_TOP / 1e5, "bottom": 1 + ET_BITS * NI_BOT / 1e5}
    pc = lambda v, d=1: f"{v * 100:+.{d}f}%".replace("-", "−")
    t = stats["top"]
    hr = next(r for r in rows if r["scene"] == "hotspot_read")
    conclusion = None
    if t["n"]:
        conclusion = (f"只部署在 top：{t['n']} 个场景最差 {pc(t['worst'])}，最好 {pc(t['best'])}，几何平均 {pc(t['geomean'], 2)}，"
                      f"面积按部署计 {area['top']:.3f} < 1.3。")
        if hr["bottom"] and hr["off"]:
            conclusion += f"只部署在 bottom 时 hotspot 读仅 {pc(hr['bottom'] / hr['off'] - 1)}：收益来自 top 的 Dat 环。"
    out = {"generated": now(), "rows": rows, "complete": not missing, "stats": stats, "area": area, "conclusion": conclusion,
           "scenes_total": len(SCENES), "runs_found": n_ok, "runs_expected": n_exp, "missing": missing,
           "note": "stats are over rows with data (stats.*.n); the conclusion text uses that n (old text said 15 scenes)"}
    print(f"[etag_scope] {n_ok}/{n_exp} runs finished")
    for m in missing:
        print(f"  NOT OK {m['status']:12} {m['dir']} {m['detail']}")
    dump(JSON_DIR / "etag_scope_v3.json", out)


def main():
    ms, runs = seed0_table()
    build_load_curve()
    build_dstwin_sweep({k: v for k, v in runs.items() if k[0] in OPS})
    build_scope(ms)
    build_etag_scope(ms)
    top3 = ["tagwin", "srcfc", "etag_fc"]
    try:
        import json
        top3 = json.loads((OUT / "noc_rank10_v3" / "top3.json").read_text())["top3"]
    except Exception:
        pass
    ua, ua_issues, found, exp, extra = load_uarch(top3)
    print(f"[uarch] {found}/{exp} runs finished (written into data_v3.json by make_data_v3.py; top3 {top3})")
    for i in ua_issues:
        print(f"  NOT OK {i['status']:12} {i['dir']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
