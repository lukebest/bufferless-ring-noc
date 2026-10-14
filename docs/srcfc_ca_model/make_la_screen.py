#!/usr/bin/env python3
"""Aggregate a lookahead screening run (run_soc.py --batch-alw-screen with la=<n> configs) into la_screen.json.

  MPLCONFIGDIR=/tmp/mpl artifacts/soc_sim/venv/bin/python docs/srcfc_ca_model/make_la_screen.py [--skip=NAME,..] [RUN_DIR ...]

Default RUN_DIR: out/alw_screen_new (off/srcfc/dstwin12 references), out/la_screen (+ out/la_screen2 if present).
Metrics and completion rule are those of make_alw_screen.py. Bypass stats come from summary.json
(look_bypassed, look_dist_max, look_dist_mean).
Winner: hotspot_read mean within 5 % of dstwin12, uniform_read <= off + 1 %, every collective <= off + 3 %.
"""
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import make_alw_screen as m  # noqa: E402

REPO = m.REPO
SCENES = m.SCENES
HOT = m.HOT
REFS = m.REFS


def bypass(run):
    j = json.loads((Path(run["dir"]) / "C" / "summary.json").read_text())
    return {"la": j.get("dst_win_lookahead"), "n": j.get("look_bypassed"), "max": j.get("look_dist_max"),
            "mean": j.get("look_dist_mean"), "issued": (j.get("traffic") or {}).get("done")}


def main():
    skip = set()
    roots = []
    for a in sys.argv[1:]:
        if a.startswith("--skip="):
            skip.update(x for x in a[7:].split(",") if x)
        else:
            roots.append(Path(a).resolve())
    if not roots:
        roots = [REPO / "out" / "alw_screen_new"] + [p for p in (REPO / "out" / "la_screen", REPO / "out" / "la_screen2")
                                                     if p.exists()]
    order, data, meta = m.collect(roots)
    order = [c for c in order if c not in skip]
    cfgs = [c for c in REFS if c in order] + [c for c in order if c not in REFS]
    res = {"run_dirs": [str(r) for r in roots], "scenes": SCENES, "bound_ns": m.BOUND, "configs": {},
           "metric": "hotspot/uniform_read: phase_summary row0 makespan_ns; collectives: max last_done - min first_issue"}
    incomplete = []
    for c in cfgs:
        ent = {"meta": meta.get(c, {}), "scenes": {}, "bypass": {}}
        for sc in SCENES:
            runs = data[c].get(sc, {})
            mean, lo, hi, n, exp, per = m.scene_value(runs, sc)
            if n < exp:
                incomplete.append((c, sc, f"{n}/{exp} complete"))
            for s, r in runs.items():
                if not r["complete"]:
                    incomplete.append((c, sc + (f"_s{s}" if sc == HOT else ""),
                                       f"done={r['done']}/{r['expected']} abort='{r['abort']}'"))
            ent["scenes"][sc] = {"mean": mean, "min": lo, "max": hi, "n": n, "expected": exp,
                                 "seeds": {str(s): v for s, v in sorted(per.items())},
                                 "done": {str(s): [r["done"], r["expected"]] for s, r in sorted(runs.items())}}
            b = {str(s): bypass(r) for s, r in sorted(runs.items())}
            if any((x["la"] or 0) > 1 for x in b.values()):
                ent["bypass"][sc] = b
        res["configs"][c] = ent
    for c in cfgs:
        for sc in SCENES:
            e = res["configs"][c]["scenes"][sc]
            for ref in ("off", "dstwin12"):
                rm = res["configs"].get(ref, {}).get("scenes", {}).get(sc, {}).get("mean")
                e["vs_" + ref + "_pct"] = m.pct(e["mean"], rm)
    res["incomplete"] = incomplete
    crit = {}
    for c in cfgs:
        if c in REFS:
            continue
        s = res["configs"][c]["scenes"]
        v = {"hotspot_vs_dstwin12_pct": s[HOT]["vs_dstwin12_pct"], "uniform_vs_off_pct": s["uniform_read"]["vs_off_pct"],
             "coll_vs_off_pct": {x: s[x]["vs_off_pct"] for x in SCENES[2:]}}
        ok_h = v["hotspot_vs_dstwin12_pct"] is not None and v["hotspot_vs_dstwin12_pct"] <= 5.0
        ok_u = v["uniform_vs_off_pct"] is not None and v["uniform_vs_off_pct"] <= 1.0
        ok_c = all(p is not None and p <= 3.0 for p in v["coll_vs_off_pct"].values())
        v.update(hotspot_ok=ok_h, uniform_ok=ok_u, collectives_ok=ok_c, winner=ok_h and ok_u and ok_c)
        crit[c] = v
    res["criteria"] = crit
    (HERE / "la_screen.json").write_text(json.dumps(res, indent=1))
    print("wrote", HERE / "la_screen.json")

    def cell(c, sc):
        e = res["configs"][c]["scenes"][sc]
        if e["mean"] is None:
            return "n/a", "", ""
        t = f"{e['mean']:.0f}"
        if sc == HOT:
            t += f" [{e['min']:.0f}-{e['max']:.0f}]"
        if e["n"] < e["expected"]:
            t += f" ({e['n']}/{e['expected']})"
        f = lambda p: "" if p is None else f"{p:+.1f}%"
        return t, f(e["vs_off_pct"]), f(e["vs_dstwin12_pct"])
    w = 24
    print("\nmakespan ns (hotspot_read: mean of 3 seeds [min-max]); 2nd line % vs off, 3rd line % vs dstwin12")
    print(f"{'config':12}" + "".join(f"{sc:>{w if sc == HOT else 14}}" for sc in SCENES))
    for c in cfgs:
        cells = [cell(c, sc) for sc in SCENES]
        for i in range(3):
            print(f"{(c if i == 0 else ''):12}" + "".join(f"{cl[i]:>{w if sc == HOT else 14}}" for cl, sc in zip(cells, SCENES)))
    print("\nbypass stats (issues that bypassed the head: n, max dist, mean dist), per scene (hotspot: per seed)")
    for c in cfgs:
        b = res["configs"][c]["bypass"]
        if not b:
            continue
        parts = []
        for sc in SCENES:
            if sc in b:
                parts.append(f"{sc}: " + "/".join(f"{x['n']},{x['max']},{x['mean']:.2f}" for x in b[sc].values()))
        print(f"  {c}: " + "; ".join(parts))
    print("\ncriteria:")
    for c, v in crit.items():
        if None in (v["hotspot_vs_dstwin12_pct"], v["uniform_vs_off_pct"]) or None in v["coll_vs_off_pct"].values():
            print(f"  {c:12} incomplete data")
            continue
        worst = max(v["coll_vs_off_pct"], key=v["coll_vs_off_pct"].get)
        print(f"  {c:12} hot_vs_dw12={v['hotspot_vs_dstwin12_pct']:+.1f}% ({'ok' if v['hotspot_ok'] else 'FAIL'}) "
              f"uni_vs_off={v['uniform_vs_off_pct']:+.1f}% ({'ok' if v['uniform_ok'] else 'FAIL'}) "
              f"coll_worst={v['coll_vs_off_pct'][worst]:+.1f}% [{worst}] ({'ok' if v['collectives_ok'] else 'FAIL'}) "
              f"-> {'WINNER' if v['winner'] else 'no'}")
    if incomplete:
        print("\nINCOMPLETE runs:")
        for x in incomplete:
            print("  ", *x)
    else:
        print("\nall runs complete (done == expected, no abort)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
