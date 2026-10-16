#!/usr/bin/env python3
"""Four-operation multi-seed statistics of the v3 data -> robust_v3.json.

  python3 docs/srcfc_ca_model/make_robust_v3.py        (re-runnable; run again whenever noc_robust_v3 gains finished runs)

Inputs (only out/*_v3): noc_robust_v3 (off srcfc offp1 srcfcp1 rec la16 la16_64), noc_oldsch_robust_v3 (etag_fc itag_age
itag_deficit seeds 1,2 / 2,3) and noc_pareto4_v3 (seed 0: order_seed 0 / inject_seed 1, schemes off srcfc etag_fc itag_age
itag_deficit). Helpers (read_run, paired, ...) come from make_data_v3.py.

Seed id = the sampled seed: order_seed for uniform_read/uniform_write, inject_seed for hotspot_read/hotspot_write
(robust dirs are <scene>_<cfg>_s<seed>). NOTE: the old deck/old cc_dstwin data labelled hotspot inject_seed 1 as "seed 0";
here hotspot seeds are the raw inject seeds 1,2,3 (hotspot seed 1 == the old "seed 0" == the noc_pareto4_v3 run).
Configs (run.json: dst_win_read, dst_win_port, dst_win_lookahead, cc_scheme):
  off, srcfc (port 0) | offp1, srcfcp1 (port 1, window 0) | rec (W12 port1) | la16 (W16 port1 lookahead16) |
  la16_64 (W16 port1 lookahead64) | etag_fc, itag_age, itag_deficit (port 0)
REFERENCE RULE: port-1 configs (offp1, srcfcp1, rec, la16, la16_64) are paired against the port-1 control offp1 (vs_off) and
srcfcp1 (vs_srcfc) as a PRECAUTION (the control differs from off only by dst_win_port 1 / window 0). That port 1 changes the seeded
workload is NOT established: uniform_read is not reproducible run-to-run (off s1 = 17450/19717/20300 ticks in different batches) and
in out/noc_ctl_e6bf_v3 off and offp1 are bit-identical on seeds 1 and 4. The pairing is done on uniform_read/hotspot_read AND (since the
offp1 write controls exist) uniform_write/hotspot_write, over the common seeds. There is no srcfcp1 write run: a port-1 config's vs_srcfc
on the write scenes falls back to srcfc and is flagged 'confounded'. vs_off_unmatched / vs_srcfc_unmatched give the comparison against the port-0 reference for transparency.
LA16 WRITE SCENES: the la16 write runs of noc_robust_v3 were produced by the pre-fix binary (8db82e46: a read-only window
perturbed write traffic) and are INVALID. la16 write numbers are taken from out/la_wfix (<scene>_la16_s<seed>, new binary
e6bfb0cd, TrafficGen op_windowed fix; uniform_write seeds 0..3, hotspot_write seeds 1..3). Their source dir is recorded per
seed in blocks['sources'] plus block['source_root'] / block['superseded_pre_fix'] (the discarded old makespans), and
checks.write_la16_fix. Each paired block records ref, ref_reason, n and the seed list.
Paired mean = sum(cfg)/sum(ref) - 1 over the common seeds (as make_dstwin_data.paired); worst/best = max/min per-seed ratio.
std = sample standard deviation (n-1).

COMPLETENESS: a run counts only if summary.json has no abort_note and traffic.done == expected_txns (and run.json agrees
with the v3 config and with the config's signature). Every scheduled run that is not counted is listed in
completeness.issues (missing / not_finished = queued or running / incomplete); each block carries expected_seeds,
missing_seeds and complete. Statistics are always computed over the finished seeds with n and the seed list recorded;
nothing is silently averaged over fewer seeds than reported.
Output schema: four_ops[scene] = {bound_ns, seed_kind, schemes: {cfg: {seeds, n, mean, min, max, std, vs_off, vs_srcfc, ...}}}
(same nesting as dstwin_raw.json four_ops; the old key 'dstwin' is now 'rec').
"""
import sys

from make_data_v3 import (BOUND_NS, OPS, OUT, REPO, dump, mean, now, paired, read_run, rel, seed_kind, stat_block, JSON_DIR)

CONFIGS = ["off", "srcfc", "offp1", "srcfcp1", "rec", "la16", "la16_64", "etag_fc", "itag_age", "itag_deficit"]
OLD = ["etag_fc", "itag_age", "itag_deficit"]
PORT1 = {"offp1", "srcfcp1", "rec", "la16", "la16_64"}
# expected run.json signature (dst_win_read, dst_win_write, dst_win_port, dst_win_lookahead) and cc_scheme
SIG = {"off": (0, 0, 0, 0, "none"), "srcfc": (0, 0, 0, 0, "srcfc"), "offp1": (0, 0, 1, 0, "none"),
       "srcfcp1": (0, 0, 1, 0, "srcfc"), "rec": (12, 0, 1, 0, "none"), "la16": (16, 0, 1, 16, "none"),
       "la16_64": (16, 0, 1, 64, "none"), "etag_fc": (0, 0, 0, 0, "none"), "itag_age": (0, 0, 0, 0, "none"),
       "itag_deficit": (0, 0, 0, 0, "none")}
DESC = {"off": "baseline", "srcfc": "srcfc (port 0)", "offp1": "off with dst_win_port 1 (window 0): port-1 control (precaution)",
        "srcfcp1": "srcfc with dst_win_port 1 (window 0)", "rec": "dstwin W12 port1 (old recommended)",
        "la16": "W16 port1 lookahead 16", "la16_64": "W16 port1 lookahead 64",
        "etag_fc": "etag_fc", "itag_age": "itag_age", "itag_deficit": "itag_deficit"}
SEED0 = {"uniform_read": 0, "uniform_write": 0, "hotspot_read": 1, "hotspot_write": 1}   # the noc_pareto4_v3 sample
P4_CFG = ["off", "srcfc"] + OLD                                                           # pareto4 schemes usable as seed-0 sample
ROBUST = OUT / "noc_robust_v3"
LAWFIX = OUT / "la_wfix"             # valid la16 write runs (post write-fix binary)
LA_WRITE_FIX = {"uniform_write": [0, 1, 2, 3], "hotspot_write": [1, 2, 3]}
OLDSCH = OUT / "noc_oldsch_robust_v3"
PARETO = OUT / "noc_pareto4_v3"


def expected_seeds():
    """scheduled seeds per (scene, cfg), from launch_v4.sh (+ extra/redo batches)"""
    e = {}
    for sc in OPS:
        hot = sc.startswith("hotspot")
        full = [1, 2, 3] if hot else [0, 1, 2, 3, 4, 5]
        for c in CONFIGS:
            e[(sc, c)] = []
        for c in ("off", "srcfc"):
            e[(sc, c)] = list(full)
        for c in OLD:
            e[(sc, c)] = [1, 2, 3] if hot else [0, 1, 2]
        if sc in ("uniform_read", "hotspot_read"):
            for c in ("rec", "la16", "la16_64"):
                e[(sc, c)] = list(full)
            for c in ("offp1", "srcfcp1"):
                e[(sc, c)] = [1, 2, 3] if hot else [1, 2, 3, 4, 5]    # seed 0 of the port-1 references was not scheduled (UR)
        else:
            e[(sc, "la16")] = list(LA_WRITE_FIX[sc])                  # out/la_wfix (post-fix binary)
            e[(sc, "offp1")] = [1, 2, 3] if hot else [0, 1, 2, 3]     # write controls (noc_robust_v3)
    return e


def candidates(sc, cfg, seed):
    """run directories that can supply (scene, cfg, seed), in order of preference"""
    c = []
    if cfg == "la16" and sc in LA_WRITE_FIX:       # the old noc_robust_v3 la16 write runs are pre-fix (invalid): never used
        return [LAWFIX / f"{sc}_la16_s{seed}"]
    if cfg in OLD and seed != SEED0[sc]:
        c.append(OLDSCH / f"{sc}_{cfg}_s{seed}")
    if cfg not in OLD:
        c.append(ROBUST / f"{sc}_{cfg}_s{seed}")
    if cfg in P4_CFG and seed == SEED0[sc]:
        c.append(PARETO / f"{sc}_{cfg}")
    return c


def scan_extra():
    """seed-suffixed dirs in the robust dirs: {(scene, cfg, seed)} found on disk (to detect unscheduled runs)"""
    found = set()
    for root in (ROBUST, OLDSCH, LAWFIX):
        if not root.is_dir():
            continue
        for d in root.iterdir():
            if not d.is_dir() or "_s" not in d.name:
                continue
            for sc in OPS:
                if d.name.startswith(sc + "_"):
                    cfg, _, s = d.name[len(sc) + 1:].rpartition("_s")
                    if s.isdigit():
                        if root == ROBUST and cfg == "la16" and sc in LA_WRITE_FIX:
                            continue            # superseded pre-fix runs (reported in checks.write_la16_fix)
                        if root == LAWFIX and not (cfg == "la16" and sc in LA_WRITE_FIX and int(s) in LA_WRITE_FIX[sc]):
                            continue            # la_wfix only supplies the la16 write runs
                        found.add((sc, cfg, int(s)))
    return found


def signature_ok(sc, cfg, run):
    """-> '' if the run.json of the run matches the config signature, else a description"""
    m, want = run["meta"], SIG[cfg]
    bad = []
    for k, w in zip(("dst_win_read", "dst_win_write", "dst_win_port", "dst_win_lookahead"), want[:4]):
        if k in m and m[k] != w:
            bad.append(f"{k}={m[k]} (want {w})")
    if run["cc_scheme"] is not None and run["cc_scheme"] != want[4]:
        bad.append(f"cc_scheme={run['cc_scheme']} (want {want[4]})")
    return ",".join(bad)


def main():
    exp = expected_seeds()
    extra = scan_extra()
    samples, sources, sigs, builds = {}, {}, {}, {}
    issues, dup_checks, sig_issues, unscheduled, seed_mismatch = [], [], [], [], []
    n_exp = n_ok = 0
    for sc in OPS:
        for cfg in CONFIGS:
            seeds = sorted(set(exp[(sc, cfg)]) | {s for (a, b, s) in extra if a == sc and b == cfg})
            samples[(sc, cfg)], sources[(sc, cfg)] = {}, {}
            for s in seeds:
                scheduled = s in exp[(sc, cfg)]
                if not scheduled:
                    unscheduled.append({"scene": sc, "cfg": cfg, "seed": s})
                n_exp += scheduled
                oks, first_bad = [], None
                for d in candidates(sc, cfg, s):
                    r = read_run(d, sc)
                    if r["status"] == "ok":
                        sg = signature_ok(sc, cfg, r)
                        sd = r["meta"].get(seed_kind(sc))
                        if sg:
                            r["status"], r["abort"] = "bad_config", sg
                            sig_issues.append({"scene": sc, "cfg": cfg, "seed": s, "dir": r["dir"], "detail": sg})
                        elif sd is not None and sd != s:
                            r["status"], r["abort"] = "bad_config", f"{seed_kind(sc)}={sd} != dir seed {s}"
                            seed_mismatch.append({"dir": r["dir"], "detail": r["abort"]})
                    if r["status"] == "ok":
                        oks.append(r)
                    else:   # keep the most informative failure: incomplete/error/bad_config > not_finished > missing
                        weight = {"missing": 0, "not_finished": 1}
                        if first_bad is None or weight.get(r["status"], 2) > weight.get(first_bad["status"], 2):
                            first_bad = r
                if oks:
                    samples[(sc, cfg)][s] = oks[0]["makespan"]
                    sources[(sc, cfg)][s] = oks[0]["dir"]
                    builds.setdefault(oks[0]["build"], 0)
                    builds[oks[0]["build"]] += 1
                    sigs.setdefault((sc, cfg), oks[0]["meta"])
                    n_ok += scheduled
                    if len(oks) > 1:
                        dup_checks.append({"scene": sc, "cfg": cfg, "seed": s, "dirs": [o["dir"] for o in oks],
                                           "makespans": [o["makespan"] for o in oks],
                                           "equal": all(abs(o["makespan"] - oks[0]["makespan"]) < 1e-6 for o in oks)})
                elif scheduled:
                    issues.append({"scene": sc, "cfg": cfg, "seed": s, "dir": (first_bad or {}).get("dir"),
                                   "status": (first_bad or {"status": "missing"})["status"],
                                   "detail": f"done={first_bad['done']}/{first_bad['expected']} abort='{first_bad['abort']}'"
                                   if first_bad and first_bad["status"] in ("incomplete", "bad_config", "error") else ""})

    # ---------------------------------------------------------------- statistics
    def ref_for(sc, cfg, base):
        """reference config for the paired comparison of cfg against 'off' or 'srcfc'; -> (name, reason, confounded)"""
        pair = {"off": "offp1", "srcfc": "srcfcp1"}[base]
        if cfg not in PORT1:
            return base, "same config family (dst_win_port 0)", False
        if sc in ("uniform_read", "hotspot_read") or base == "off":   # offp1 exists for all four ops
            return pair, "precaution: compare port-1 configs with the port-1 control of the base scheme (a port-1 workload effect is not established; UR is not reproducible run-to-run)", False
        return base, ("no srcfcp1 write run exists: confounded if port 1 changes the write workload "
                      "(see checks.write_identity)"), True

    # pre-fix la16 write runs (noc_robust_v3, binary 8db82e46): INVALID, listed for transparency only
    superseded = {sc: {} for sc in LA_WRITE_FIX}
    for sc in LA_WRITE_FIX:
        for d in sorted(ROBUST.glob(f"{sc}_la16_s*")):
            sd = d.name.rpartition("_s")[2]
            if sd.isdigit():
                r = read_run(d, sc)
                superseded[sc][sd] = {"dir": r["dir"], "status": r["status"], "makespan": r["makespan"], "build": r["build"]}
    four, identity = {}, {}
    for sc in OPS:
        per = {"bound_ns": BOUND_NS[sc], "seed_kind": seed_kind(sc), "schemes": {}}
        for cfg in CONFIGS:
            smp = samples[(sc, cfg)]
            blk = stat_block(smp)
            blk["description"] = DESC[cfg]
            blk["port"] = SIG[cfg][2]
            blk["expected_seeds"] = exp[(sc, cfg)]
            blk["scheduled"] = bool(exp[(sc, cfg)])
            blk["missing_seeds"] = [s for s in exp[(sc, cfg)] if s not in smp]
            blk["complete"] = bool(exp[(sc, cfg)]) and not blk["missing_seeds"]
            blk["sources"] = {str(k): v for k, v in sorted(sources[(sc, cfg)].items())}
            blk["signature"] = {k: v for k, v in sigs.get((sc, cfg), {}).items() if k in ("dst_win_read", "dst_win_write", "dst_win_port", "dst_win_lookahead")}
            blk["mean_over_bound"] = blk["mean"] / BOUND_NS[sc] if blk["mean"] else None
            for base in ("off", "srcfc"):
                rn, why, conf = ref_for(sc, cfg, base)
                p = paired(smp, samples[(sc, rn)], rn, why)
                p["confounded"] = conf
                blk["vs_" + base] = p
                if rn != base:      # transparency: against the port-0 reference of the same scheme
                    blk["vs_" + base + "_unmatched"] = paired(smp, samples[(sc, base)], base, "port-0 reference (transparency; difference includes run-to-run variation)")
            if cfg == "offp1":      # the matched reference of offp1 is itself; vs_off_unmatched is the port-0 comparison
                blk["vs_off_unmatched"] = paired(smp, samples[(sc, "off")], "off", "port-0 reference (transparency; difference includes run-to-run variation)")
            if cfg == "srcfcp1":
                blk["vs_srcfc_unmatched"] = paired(smp, samples[(sc, "srcfc")], "srcfc", "port-0 reference (transparency; difference includes run-to-run variation)")
            if cfg == "la16" and sc in LA_WRITE_FIX:
                blk["source_root"] = rel(LAWFIX)
                blk["source_note"] = ("post-fix binary (TrafficGen op_windowed fix, e6bfb0cd); the pre-fix noc_robust_v3 la16 write runs are "
                                      "invalid and listed in superseded_pre_fix only")
                blk["superseded_pre_fix"] = superseded[sc]
            per["schemes"][cfg] = blk
        four[sc] = per

    # write scenes: la16 has write window 0 -> must equal the matched control offp1 (same dst_win_port 1, no window)
    for sc in LA_WRITE_FIX:
        for s_, v in samples[(sc, "la16")].items():
            o1, o0 = samples[(sc, "offp1")].get(s_), samples[(sc, "off")].get(s_)
            identity[f"{sc}_s{s_}"] = {
                "la16": v, "offp1": o1, "diff_vs_offp1_pct": None if o1 is None else (v / o1 - 1) * 100,
                "identical_to_offp1": None if o1 is None else abs(v - o1) < 1e-6,
                "off": o0, "diff_vs_off_pct": None if o0 is None else (v / o0 - 1) * 100,
                "source": sources[(sc, "la16")].get(s_),
                "pre_fix": (superseded[sc].get(str(s_)) or {}).get("makespan")}
    # off / srcfc vs port-1 twins (informational: not a demonstrated workload effect)
    port_effect = {}
    for sc in OPS:
        for a, b in (("off", "offp1"), ("srcfc", "srcfcp1")):
            com = sorted(set(samples[(sc, a)]) & set(samples[(sc, b)]))
            port_effect[f"{sc}:{b}_vs_{a}"] = {s: {a: samples[(sc, a)][s], b: samples[(sc, b)][s],
                                                  "equal": abs(samples[(sc, a)][s] - samples[(sc, b)][s]) < 1e-6} for s in com}
    anchors = {"uniform_read": 4334.0, "uniform_write": 4769.2, "hotspot_read": 26844.6, "hotspot_write": 14104.6}
    anchor = {sc: {"value": samples[(sc, "off")].get(SEED0[sc]), "expected": v,
                   "ok": samples[(sc, "off")].get(SEED0[sc]) == v} for sc, v in anchors.items()}

    out = {
        "generated": now(), "ops": OPS, "configs": CONFIGS, "four_ops": four,
        "completeness": {"scheduled_runs": n_exp, "ok": n_ok, "issues": issues, "unscheduled_runs_found": unscheduled,
                         "complete": not issues,
                         "by_scene": {sc: {cfg: {"n": four[sc]["schemes"][cfg]["n"], "expected": exp[(sc, cfg)],
                                                 "missing": four[sc]["schemes"][cfg]["missing_seeds"]}
                                           for cfg in CONFIGS if exp[(sc, cfg)]} for sc in OPS}},
        "checks": {"off_anchor_seed0": anchor, "duplicate_sources": dup_checks,
                   "duplicate_sources_all_equal": all(d["equal"] for d in dup_checks),
                   "config_signature_issues": sig_issues, "seed_field_mismatch": seed_mismatch,
                   "write_identity": identity,
                   "write_la16_fix": {"source": rel(LAWFIX), "binary": "e6bfb0cd (TrafficGen op_windowed fix)",
                                      "superseded_pre_fix": superseded,
                                      "max_abs_diff_vs_offp1_ns": max([abs(v["la16"] - v["offp1"]) for v in identity.values()
                                                                       if v["offp1"] is not None] or [None]) if identity else None,
                                      "n_pairs": sum(1 for v in identity.values() if v["offp1"] is not None)},
                   "port1_vs_port0_twins": port_effect, "builds": builds},
        "notes": ["seed id = order_seed (uniform) / inject_seed (hotspot); hotspot seed 1 == old 'seed 0' == noc_pareto4_v3",
                  "port-1 configs are paired with the port-1 controls offp1/srcfcp1 as a precaution (a port-1 workload effect is not established; uniform_read is not reproducible run-to-run, see the deck limits slide)",
                  "write scenes: la16 comes from out/la_wfix (post-fix binary; noc_robust_v3 la16 write runs are pre-fix and invalid) and is paired with offp1 (same dst_win_port 1, window 0) -> identical (delta 0, max abs diff 0.0 ns, all 7 seeds); on writes offp1 == off too (all pairs identical)",
                  "offp1/srcfcp1 seed 0 (uniform_read) was not scheduled: port-1 vs port-1 pairs use seeds 1..5 only",
                  "rec/la16_64 are not scheduled for write scenes (window is read-only); srcfcp1 has no write runs"],
    }
    dump(JSON_DIR / "robust_v3.json", out)

    # ---------------------------------------------------------------- report
    print(f"[complete] {n_ok}/{n_exp} scheduled runs counted (done == expected_txns, no abort_note)")
    for i in issues:
        print(f"  NOT OK {i['status']:12} {i['scene']} {i['cfg']} seed {i['seed']} {i['dir']} {i['detail']}")
    if unscheduled:
        print("[extra] unscheduled runs found on disk:", unscheduled)
    for sc in OPS:
        a = anchor[sc]
        print(f"[anchor] {sc} off seed {SEED0[sc]}: {a['value']} expected {a['expected']} {'OK' if a['ok'] else 'MISMATCH'}")
    print(f"[dup] {len(dup_checks)} seeds have >1 source; all equal: {out['checks']['duplicate_sources_all_equal']}")
    for d in dup_checks:
        if not d["equal"]:
            print("  DUP MISMATCH", d)
    for x in sig_issues + seed_mismatch:
        print("  CONFIG ISSUE", x)
    print("[builds]", builds)
    f = lambda p: "      n/a" if p["mean_pct"] is None else f"{p['mean_pct']:+6.1f}%({p['n']})"
    for sc in OPS:
        print(f"\n{sc} (seed kind {seed_kind(sc)}; bound {BOUND_NS[sc]:.0f} ns)")
        print(f"  {'cfg':13}{'n':>3}{'mean':>9}{'min':>9}{'max':>9}{'std':>7}  {'vs_off':>11} ref {'vs_srcfc':>11} ref   seeds / missing")
        for cfg in CONFIGS:
            b = four[sc]["schemes"][cfg]
            if not b["n"] and not b["scheduled"]:
                continue
            m = "-" if b["mean"] is None else f"{b['mean']:.1f}"
            lo = "-" if b["min"] is None else f"{b['min']:.1f}"
            hi = "-" if b["max"] is None else f"{b['max']:.1f}"
            sd = "-" if b["std"] is None else f"{b['std']:.0f}"
            print(f"  {cfg:13}{b['n']:>3}{m:>9}{lo:>9}{hi:>9}{sd:>7}  {f(b['vs_off']):>11} {b['vs_off']['ref'] or '-':8}{f(b['vs_srcfc']):>11} {b['vs_srcfc']['ref'] or '-':8}"
                  f" {sorted(map(int, b['seeds']))} miss {b['missing_seeds']}")
    print("\n[write identity] la16 (out/la_wfix) vs offp1 (write window 0 => must be identical); off shown for comparison:")
    for k, v in identity.items():
        d1 = "n/a" if v["diff_vs_offp1_pct"] is None else f"{v['diff_vs_offp1_pct']:+.3f}%"
        d0 = "n/a" if v["diff_vs_off_pct"] is None else f"{v['diff_vs_off_pct']:+.2f}%"
        print(f"  {k}: la16 {v['la16']} offp1 {v['offp1']} diff {d1} identical={v['identical_to_offp1']} | off {v['off']} ({d0}) | pre-fix {v['pre_fix']}")
    print("[write la16 fix]", {k: v for k, v in out["checks"]["write_la16_fix"].items() if k != "superseded_pre_fix"})
    print("[port twins] off/offp1 and srcfc/srcfcp1 equal per seed:")
    for k, v in port_effect.items():
        print(f"  {k}: " + " ".join(f"s{s}={'=' if e['equal'] else 'DIFF'}" for s, e in v.items()))
    return 0


if __name__ == "__main__":
    sys.exit(main())
