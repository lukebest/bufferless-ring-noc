#!/usr/bin/env python3
"""Collective-communication results of the v3 data -> coll_v3.json.

  python3 docs/srcfc_ca_model/make_coll_v3.py        (re-runnable; run again as noc_coll_la_v3 / noc_coll_dw_j_v3 finish)

Inputs (only out/*_v3), run dir names <scene>_<cfg>_j<jitter seed>:
  noc_coll_dw_v3     seed 0: 7 scenes (broadcast gather reduce allgather allreduce alltoall allgather_c4) x
                     14 configs (11 schemes + rec = dstwin W12 port1, w8, w16 = W8/W16 port1)
  noc_coll_dw_j_v3   jitter seeds 1,2: off srcfc rec w8 w16
  noc_coll_la_v3     la16 (W16 port1 lookahead 16) and la16_64 (W16 port1 lookahead 64), jitter seeds 0,1,2
Seeds are start_jitter_seed (each core's collective start is delayed 0-15 cycles); all seeds of a config share the workload.
Metric: makespan = max(last_done_ns) - min(first_issue_ns) over all phase_summary.csv rows (as make_alw_screen.py).
Paired statistics over the COMMON jitter seeds: paired mean = sum(cfg)/sum(ref) - 1, worst/best = max/min per-seed ratio;
references off, srcfc and rec (the old recommended dstwin W12). Collectives are issued in plan order and do not depend on
dst_win_port (the deck states per-port blocking has no effect on them), so port-1 configs are paired with plain 'off'. No
offp1 collective run exists, so this is an assumption, recorded in notes.
Expected seeds per config: off srcfc rec w8 w16 la16 la16_64 = [0,1,2]; the nine other schemes = [0] (single sample).
COMPLETENESS: a run counts only if summary.json has no abort_note and traffic.done == expected_txns and run.json agrees with
the config (dst_win_read/port/lookahead, start_jitter_seed). Not-counted scheduled runs are listed in completeness.issues; each
config block has expected_seeds / missing_seeds / complete and n + the seed list of what was averaged.
Schema (as dstwin_raw.json 'collectives'): scenes[sc].schemes[cfg] = {seeds, n, mean, min, max, std, expected_seeds, complete,
vs_off, vs_srcfc, vs_rec}; scenes[sc].sensitivity {w8, w16}; summary[cfg].vs_off|vs_srcfc|vs_rec = {n_scenes, geomean_pct,
worst_pct, worst_scene, best_pct, best_scene, min_n, max_n, wins, losses, ties}; runs_found / runs_expected / complete.
(old key 'dstwin' is now 'rec'.)
root_read_rate (old: gather_c32 root-read phase, implied RTT = W*512/rate) is DROPPED: it needs gather_c32, which was removed
from the v3 study; the old steady state (3840 root reads) does not exist in plain gather (120 reads), so no RTT is inferred.
root_read_rate.info_gather_phase1_seed0 only lists bytes / makespan / rate of the plain gather read phase (information).
"""
import math
import sys

from make_data_v3 import (COLL_SCENES, JSON_DIR, OUT, SCHEMES, dump, mean, now, paired, read_run, stat_block)

BASE = SCHEMES                                       # 11 pareto4 schemes
EXTRA_DW = ["rec", "w8", "w16"]
LA = ["la16", "la16_64"]
CONFIGS = BASE + EXTRA_DW + LA
MULTI = ["off", "srcfc", "rec", "w8", "w16", "la16", "la16_64"]          # configs with jitter seeds 0,1,2
SIG = {c: (0, 0, 0, 0) for c in BASE}                                     # (dst_win_read, dst_win_write, port, lookahead)
SIG.update({"rec": (12, 0, 1, 0), "w8": (8, 0, 1, 0), "w16": (16, 0, 1, 0), "la16": (16, 0, 1, 16), "la16_64": (16, 0, 1, 64)})
DESC = {"rec": "dstwin W12 port1 (old recommended)", "w8": "dstwin W8 port1", "w16": "dstwin W16 port1",
        "la16": "W16 port1 lookahead 16", "la16_64": "W16 port1 lookahead 64"}
ROOT0, ROOTJ, ROOTLA = OUT / "noc_coll_dw_v3", OUT / "noc_coll_dw_j_v3", OUT / "noc_coll_la_v3"


def expected_seeds(cfg):
    return [0, 1, 2] if cfg in MULTI else [0]


def run_dir(sc, cfg, seed):
    root = ROOTLA if cfg in LA else (ROOT0 if seed == 0 else ROOTJ)
    return root / f"{sc}_{cfg}_j{seed}"


def sig_issue(cfg, seed, run):
    m = run["meta"]
    bad = [f"{k}={m[k]} (want {w})" for k, w in zip(("dst_win_read", "dst_win_write", "dst_win_port", "dst_win_lookahead"), SIG[cfg])
           if k in m and m[k] != w]
    if "start_jitter_seed" in m and m["start_jitter_seed"] != seed:
        bad.append(f"start_jitter_seed={m['start_jitter_seed']} (want {seed})")
    return ",".join(bad)


def summarize(coll, cfg, ref):
    """aggregate over scenes of the paired vs_<ref> blocks (make_dstwin_data.coll_summary)"""
    rows = []
    for sc in COLL_SCENES:
        p = coll[sc]["schemes"][cfg]["vs_" + ref]
        if p["n"]:
            rows.append((sc, p["mean_pct"], p["n"]))
    if not rows:
        return {"n_scenes": 0}
    geo = math.exp(mean([math.log(1 + r[1] / 100) for r in rows])) - 1
    w, b = max(rows, key=lambda r: r[1]), min(rows, key=lambda r: r[1])
    return {"n_scenes": len(rows), "geomean_pct": geo * 100, "worst_pct": w[1], "worst_scene": w[0],
            "best_pct": b[1], "best_scene": b[0], "min_n": min(r[2] for r in rows), "max_n": max(r[2] for r in rows),
            "wins": sum(1 for r in rows if r[1] < -0.05), "losses": sum(1 for r in rows if r[1] > 0.05),
            "ties": sum(1 for r in rows if abs(r[1]) <= 0.05)}


def gather_phase1():
    """INFORMATION ONLY (no RTT inference): plain gather phase 1 (root reads 120 x 512 B), jitter seed 0, per config:
    bytes, makespan_ns of the phase row and the resulting rate. Plain gather has only 120 reads, so this is not a
    window-saturated steady state."""
    import csv
    out = {}
    for cfg in ("off", "rec", "w8", "w16", "la16", "la16_64"):
        f = run_dir("gather", cfg, 0) / "C" / "out" / "phase_summary.csv"
        try:
            r = next(x for x in csv.DictReader(open(f)) if int(x["phase"]) == 1)
            out[cfg] = {"bytes": float(r["bytes"]), "makespan_ns": float(r["makespan_ns"]),
                        "rate_B_per_ns": float(r["bytes"]) / float(r["makespan_ns"])}
        except Exception:
            out[cfg] = None
    return out


def main():
    samples, sources, issues, sig_issues, builds = {}, {}, [], [], {}
    n_exp = n_ok = 0
    for sc in COLL_SCENES:
        for cfg in CONFIGS:
            smp, src = {}, {}
            for s in expected_seeds(cfg):
                n_exp += 1
                r = read_run(run_dir(sc, cfg, s), sc)
                if r["status"] == "ok":
                    sg = sig_issue(cfg, s, r)
                    if sg:
                        r["status"], r["abort"] = "bad_config", sg
                        sig_issues.append({"scene": sc, "cfg": cfg, "seed": s, "dir": r["dir"], "detail": sg})
                if r["status"] == "ok":
                    smp[s], src[str(s)] = r["makespan"], r["dir"]
                    n_ok += 1
                    builds[r["build"]] = builds.get(r["build"], 0) + 1
                else:
                    issues.append({"scene": sc, "cfg": cfg, "seed": s, "dir": r["dir"], "status": r["status"],
                                   "detail": f"done={r['done']}/{r['expected']} abort='{r['abort']}'" if r["status"] in ("incomplete", "bad_config", "error") else ""})
            samples[(sc, cfg)], sources[(sc, cfg)] = smp, src
    # unscheduled dirs on disk
    unsched = []
    for root in (ROOT0, ROOTJ, ROOTLA):
        if root.is_dir():
            for d in sorted(root.iterdir()):
                if d.is_dir() and "_j" in d.name:
                    stem, _, s = d.name.rpartition("_j")
                    ok = False
                    for sc in COLL_SCENES:
                        if stem.startswith(sc + "_") and s.isdigit():
                            cfg = stem[len(sc) + 1:]
                            if cfg in CONFIGS and int(s) in expected_seeds(cfg):
                                ok = run_dir(sc, cfg, int(s)) == d
                    if not ok:
                        unsched.append(str(d.relative_to(OUT.parent)))

    coll = {}
    for sc in COLL_SCENES:
        schemes = {}
        for cfg in CONFIGS:
            smp = samples[(sc, cfg)]
            b = stat_block(smp)
            b["expected_seeds"] = expected_seeds(cfg)
            b["missing_seeds"] = [s for s in expected_seeds(cfg) if s not in smp]
            b["complete"] = not b["missing_seeds"]
            b["sources"] = sources[(sc, cfg)]
            if cfg in DESC:
                b["description"] = DESC[cfg]
            if len(expected_seeds(cfg)) == 1:
                b["note"] = "single sample (jitter seed 0)"
            for ref in ("off", "srcfc", "rec"):
                why = "plain config; same plan-order workload" if cfg != ref else "self"
                if cfg in ("rec", "w8", "w16", "la16", "la16_64") and ref == "off":
                    why = "collectives are plan-ordered: dst_win_port does not change the workload (no offp1 collective run exists; assumption)"
                b["vs_" + ref] = paired(smp, samples[(sc, ref)], ref, why)
            schemes[cfg] = b
        sens = {}
        for c in ("w8", "w16"):
            s0 = samples[(sc, c)].get(0)
            sens[c] = {"makespan": s0, "n": 1 if s0 is not None else 0,
                       "vs_rec_pct": None if s0 is None or 0 not in samples[(sc, "rec")] else (s0 / samples[(sc, "rec")][0] - 1) * 100,
                       "vs_srcfc_pct": None if s0 is None or 0 not in samples[(sc, "srcfc")] else (s0 / samples[(sc, "srcfc")][0] - 1) * 100,
                       "vs_off_pct": None if s0 is None or 0 not in samples[(sc, "off")] else (s0 / samples[(sc, "off")][0] - 1) * 100,
                       "paired_vs_off_all_seeds": schemes[c]["vs_off"]}
        coll[sc] = {"schemes": schemes, "sensitivity": sens}
    summary = {cfg: {"vs_" + ref: summarize(coll, cfg, ref) for ref in ("off", "srcfc", "rec") if ref != cfg} for cfg in CONFIGS}

    out = {
        "generated": now(), "collective_scenes": COLL_SCENES, "configs": CONFIGS, "scenes": coll, "summary": summary,
        "root_read_rate": {"dropped": True, "configs": {},
                           "reason": "needs gather_c32 (removed from v3); the old steady-state RTT inference (3840 root reads) cannot be reproduced",
                           "info_gather_phase1_seed0": gather_phase1()},
        "runs_found": n_ok, "runs_expected": n_exp, "complete": not issues,
        "completeness": {"issues": issues, "unscheduled_dirs": unsched, "config_signature_issues": sig_issues, "builds": builds},
        "notes": ["seeds are start_jitter_seed (0,1,2)",
                  "port-1 configs (rec/w8/w16/la16/la16_64) are paired with plain off: collectives are issued in plan order, so dst_win_port is assumed not to change the workload (no offp1 collective run)",
                  "nine schemes (deficit dbid aimd_t20 hat_t50 ecn_t25 tagwin itag_age itag_deficit etag_fc) have a single sample (seed 0)",
                  "root_read_rate dropped (gather_c32 is not part of v3)"],
    }
    dump(JSON_DIR / "coll_v3.json", out)

    # ---------------------------------------------------------------- report
    print(f"[complete] {n_ok}/{n_exp} scheduled collective runs counted (done == expected_txns, no abort_note)")
    for i in issues:
        print(f"  NOT OK {i['status']:12} {i['scene']} {i['cfg']} j{i['seed']} {i['dir']} {i['detail']}")
    for x in sig_issues:
        print("  CONFIG ISSUE", x)
    if unsched:
        print("[extra] dirs not in the schedule:", unsched)
    print("[builds]", builds)
    f = lambda p: "      n/a" if p["mean_pct"] is None else f"{p['mean_pct']:+6.1f}%({p['n']})"
    print(f"\n{'scene':13}{'cfg':13}{'n':>2}{'mean':>9}{'min':>9}{'max':>9}  {'vs_off':>11}{'vs_srcfc':>11}{'vs_rec':>11}  missing")
    for sc in COLL_SCENES:
        for cfg in CONFIGS:
            b = coll[sc]["schemes"][cfg]
            if cfg in ("off", "srcfc", "rec", "w8", "w16", "la16", "la16_64") or cfg in ("itag_age", "etag_fc"):
                m = "-" if b["mean"] is None else f"{b['mean']:.1f}"
                lo = "-" if b["min"] is None else f"{b['min']:.1f}"
                hi = "-" if b["max"] is None else f"{b['max']:.1f}"
                print(f"{sc:13}{cfg:13}{b['n']:>2}{m:>9}{lo:>9}{hi:>9}  {f(b['vs_off']):>11}{f(b['vs_srcfc']):>11}{f(b['vs_rec']):>11}  {b['missing_seeds']}")
    print("\n[summary vs off] cfg: n_scenes geomean worst(scene) best(scene) wins/losses/ties")
    for cfg in CONFIGS:
        d = summary[cfg].get("vs_off", {"n_scenes": 0})
        if d["n_scenes"]:
            print(f"  {cfg:13} {d['n_scenes']} {d['geomean_pct']:+6.2f}% worst {d['worst_pct']:+6.1f}% ({d['worst_scene']}) "
                  f"best {d['best_pct']:+6.1f}% ({d['best_scene']}) {d['wins']}/{d['losses']}/{d['ties']} n={d['min_n']}-{d['max_n']}")
    print("[root_read_rate] dropped:", out["root_read_rate"]["reason"])
    print("  info (plain gather phase 1, seed 0, B/ns):", {k: (None if v is None else round(v["rate_B_per_ns"], 1))
                                                          for k, v in out["root_read_rate"]["info_gather_phase1_seed0"].items()})
    return 0


if __name__ == "__main__":
    sys.exit(main())
