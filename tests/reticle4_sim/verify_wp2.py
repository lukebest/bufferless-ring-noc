#!/usr/bin/env python3
"""WP2 verification: V3 zero-load D2D, V5 determinism, V6 conservation, smoke, deadlock routes.

Prints a PASS/FAIL table and saves artifacts/reticle4_sim/verify/wp2.json.
"""
import csv
import json
import math
import re
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
sys.path.insert(0, str(HERE))
import run_r4  # noqa: E402
run_3ddram = run_r4.run_3ddram

VER = REPO / "artifacts/reticle4_sim/verify"
WORK = VER / "wp2_runs"
BASE = 0.5
def _d2d_defaults():
    """Current D2dCfg defaults parsed from d2d.h so the bounds below track them."""
    src = (Path(__file__).resolve().parent / "d2d.h").read_text()
    blk = src[src.index("struct D2dCfg"):]
    return {k: int(re.search(r"uint32_t %s = (\d+);" % k, blk).group(1)) for k in ("txbuf", "bpc", "lat", "afifo_depth", "sync", "rxq")}


D2D = _d2d_defaults()
LAT, SYNC = D2D["lat"], D2D["sync"]
RET = LAT + SYNC  # D2dCfg::cret() with ret = 0
EPS = 1e-6
rows = []
extra = {}


def record(name, ok, detail):
    rows.append({"check": name, "pass": bool(ok), "detail": detail})
    print(f"{'PASS' if ok else 'FAIL'}  {name}  {detail}", flush=True)


def load(path):
    return json.loads(Path(path).read_text())


def go(exe, cfg, name, args):
    out = WORK / name
    code, wall, _ = run_r4.run_sim(exe, cfg, out, ["--mode", "global"] + [str(a) for a in args])
    return out, code, wall


def events(out):
    return list(csv.DictReader(open(out / "events.csv")))


def d2d_expect(enter, ptx, prx, lat=LAT, sync=SYNC):
    """Pop time of a flit that enters the txbuf at tx tick time `enter` (ns)."""
    arrive = enter + (1 + lat) * ptx
    k0 = math.ceil(arrive / prx - EPS)
    return k0 * prx + sync * prx, k0 * prx - arrive


def zero_load(exe, cfg):
    # Cores: local id = 8*row+col. Single flits 100 base cycles apart (network empty).
    srcs = [(0, 0), (0, 3), (0, 7), (3, 0), (3, 5), (5, 7)]  # (row, col) in R0
    for tag, ratio in (("r1.0", "1,1,1,1"), ("rx0.8", "1,0.8,1,1")):
        script, t = [], 10
        for (r, c) in srcs:
            script.append(f"3:{8 * r + c}:{48 + 8 * r + 7}:{t}")  # R0 -> R1 same row, far column
            t += 100
        out, code, _ = go(exe, cfg, "v3_1hop_" + tag, ["--traffic", "script", "--script", ",".join(script),
                                                        "--events", "--cycles", 2000, "--clk-ratio", ratio])
        ev = events(out)
        prx = BASE / float(ratio.split(",")[1])
        worst, details = 0.0, []
        for e in ev:
            enter, pop, inj, fin = (float(e[k]) for k in ("t_enter0", "t_pop0", "t_inj", "t_final"))
            exp, align = d2d_expect(enter, BASE, prx)
            worst = max(worst, abs(pop - exp))
            details.append((int(e["src"]), round(enter - inj, 3), round(pop - enter, 4), round(fin - pop, 3), round(align, 4)))
        seg = [d[2] for d in details]
        simple = (1 + LAT) * BASE + SYNC * prx
        record(f"V3 1-hop D2D segment, rx ratio {ratio.split(',')[1]}", code == 0 and worst < 1e-9 and len(ev) == len(srcs),
               f"max |measured-formula| {worst:.2e} ns; segment ns {sorted(set(seg))}; simple (1+lat)*ptx+sync*prx={simple}; "
               f"alignment ns {sorted(set(d[4] for d in details))}")
        extra["v3_1hop_" + tag] = details
        if tag == "r1.0":
            ring = details
    # Ring segments vs intra-reticle zero load for the same hop distance. The D2D node of row r is the CS
    # right after core (r,7) on the H ring, so (src -> D2D) is the intra latency (src -> core (r,7)) plus one extra
    # link; the last segment is the mirror image in R1 (D2D node right before core (r,0)).
    script, t = [], 10
    pairs = [(8 * r + c, 8 * r + 7) for (r, c) in srcs if c != 7] + [(8 * r + 0, 8 * r + 7) for r in (0,)]
    pairs = [(a, b) for a, b in pairs if a != b]
    for a, b in pairs:
        script.append(f"3:{a}:{b}:{t}")
        t += 100
    # mirror: R1 core (r,0)-> (r,7) distance c' for the final segment and R0 core (r,0)->(r,c)
    out, code, _ = go(exe, cfg, "v3_intra", ["--traffic", "script", "--script", ",".join(script), "--events",
                                              "--cycles", 2000])
    intra = {(int(e["src"]), int(e["dst"])): float(e["t_final"]) - float(e["t_inj"]) for e in events(out)}
    deltas = []
    for (r, c) in srcs:
        if c == 7:
            continue
        d = [x for x in ring if x[0] == 8 * r + c][0]
        deltas.append(round(d[1] - intra[(8 * r + c, 8 * r + 7)], 4))
    record("V3 ring segment (src->D2D tx node) = intra(src->core(r,7)) + const", len(set(deltas)) == 1,
           f"delta ns per source {deltas}; intra ns {sorted(set(round(v, 3) for v in intra.values()))}")
    extra["v3_ring_delta"] = deltas
    # last segment: D2D rx node (R1, row r, west edge) -> core(r,7): equals intra(core(r,0) -> core(r,7)) + const
    fin = [x[3] for x in ring]
    extra["v3_last_seg_ns"] = fin
    # two D2D hops R0 -> R3
    for tag, ratio in (("r1.0", "1,1,1,1"), ("mixed", "1,0.8,0.9,1")):
        script, t = [], 10
        for (r, c) in srcs[:4]:
            script.append(f"3:{8 * r + c}:{3 * 48 + 8 * 2 + 5}:{t}")  # R3 core (2,5): via R1 (row r east, then col 5 south)
            t += 100
        out, code, _ = go(exe, cfg, "v3_2hop_" + tag, ["--traffic", "script", "--script", ",".join(script),
                                                        "--events", "--cycles", 3000, "--clk-ratio", ratio])
        ev = events(out)
        per = [BASE / float(x) for x in ratio.split(",")]
        worst, rows2 = 0.0, []
        for e in ev:
            v = {k: float(e[k]) for k in ("t_inj", "t_enter0", "t_pop0", "t_enter1", "t_pop1", "t_final")}
            e0, _ = d2d_expect(v["t_enter0"], per[0], per[1])
            e1, _ = d2d_expect(v["t_enter1"], per[1], per[3])
            worst = max(worst, abs(v["t_pop0"] - e0), abs(v["t_pop1"] - e1))
            rows2.append([int(e["src"]), round(v["t_enter0"] - v["t_inj"], 3), round(v["t_pop0"] - v["t_enter0"], 4),
                          round(v["t_enter1"] - v["t_pop0"], 3), round(v["t_pop1"] - v["t_enter1"], 4),
                          round(v["t_final"] - v["t_pop1"], 3), round(v["t_final"] - v["t_inj"], 3)])
        record(f"V3 2-hop R0->R3 both D2D segments, clk {ratio}", code == 0 and worst < 1e-9 and len(ev) == 4,
               f"max |measured-formula| {worst:.2e} ns; rows [src, ring0, d2d0, turn(R1), d2d1, ring2, total] ns {rows2}")
        extra["v3_2hop_" + tag] = rows2


def strip(s):
    s = dict(s)
    for k in ("wall_s", "step_order", "batch_ns", "horizon_cap_ns"):
        s.pop(k, None)
    return json.dumps(s, sort_keys=True)


def main():
    run_3ddram.verify_originals()
    exe = run_r4.build(16)
    WORK.mkdir(parents=True, exist_ok=True)
    cfg = WORK / "cfg"
    run_r4.generate(cfg, 4, 0, True, 1)
    zero_load(exe, cfg)

    # V5 determinism / step order / batching (drain, D2D traffic)
    base = ["--traffic", "cross", "--inject-prob", "0.1", "--cycles", 4000, "--warmup", 500, "--drain", "--inject-seed", 3]
    mixed = ["--clk-ratio", "1,0.8,0.9,1"]
    cases = {
        "fwd1": [], "fwd2": [], "rev": ["--step-order", "rev"], "shuf1": ["--step-order", "shuffle:1"],
        "shuf2": ["--step-order", "shuffle:2"], "batch": ["--batch-ns", -1],
        "batch_rev": ["--batch-ns", -1, "--step-order", "rev"], "batch_shuf": ["--batch-ns", -1, "--step-order", "shuffle:9"],
        "m_fwd": mixed, "m_rev": mixed + ["--step-order", "rev"], "m_batch_shuf": mixed + ["--batch-ns", -1, "--step-order", "shuffle:4"],
        "seed4": ["--inject-seed", 4],
    }
    with ThreadPoolExecutor(12) as pool:
        res = dict(zip(cases, pool.map(lambda k: go(exe, cfg, "v5_" + k, base + cases[k]), cases)))
    sm = {k: load(v[0] / "summary.json") for k, v in res.items()}
    wall = {k: round(v[2], 1) for k, v in res.items()}
    record("V5 same seed twice -> identical", strip(sm["fwd1"]) == strip(sm["fwd2"]) and sm["fwd1"]["hash"] == sm["fwd2"]["hash"],
           f"hash {sm['fwd1']['hash']}")
    record("V5 different seed differs (sanity)", sm["seed4"]["hash"] != sm["fwd1"]["hash"], sm["seed4"]["hash"])
    ok = all(sm[k]["hash"] == sm["fwd1"]["hash"] and strip(sm[k]) == strip(sm["fwd1"]) for k in ("rev", "shuf1", "shuf2"))
    record("V5 step order fwd/rev/shuffle identical (lockstep, equal clocks)", ok,
           f"hash {sm['rev']['hash']} {sm['shuf1']['hash']} {sm['shuf2']['hash']}")
    ok = all(sm[k]["hash"] == sm["fwd1"]["hash"] and strip(sm[k]) == strip(sm["fwd1"]) for k in ("batch", "batch_rev", "batch_shuf"))
    record("V5 lockstep == batched (horizon = latency cap), any step order", ok,
           f"cap {sm['batch']['horizon_cap_ns']} ns; wall lockstep {wall['fwd1']}s batched {wall['batch']}s")
    ok = all(sm[k]["hash"] == sm["m_fwd"]["hash"] and strip(sm[k]) == strip(sm["m_fwd"]) for k in ("m_rev", "m_batch_shuf"))
    record("V5 mixed clocks 1/0.8/0.9/1: order and batching identical", ok,
           f"hash {sm['m_fwd']['hash']} cap {sm['m_batch_shuf']['horizon_cap_ns']} ns delivered {sm['m_fwd']['delivered']}")

    # V6 conservation
    bad = [k for k, s in sm.items() if not s["conservation"]["ok"] or s["deadlock"] or s["inflight_end"] != 0]
    ex = sm["fwd1"]
    record("V6 per-link and global conservation, drained (12 runs)", not bad,
           f"bad {bad}; fwd1 injected {ex['injected']} delivered {ex['delivered']} links {len(ex['links'])} "
           f"all in==out {all(l['in'] == l['out'] and l['buffered'] == 0 for l in ex['links'])}")
    extra["v5_wall_s"] = wall

    # Deadlock: routes and port counts in drain mode, heavy overload
    dl = {}
    dcases = {}
    for route in ("xy", "yx", "xy_yx"):
        for ports in ("full", "2"):
            dcases[f"dl_{route}_{ports}"] = ["--route", route, "--d2d-ports", ports]
    dcases["dl_xy_1"] = ["--route", "xy", "--d2d-ports", "1"]
    # gate_dl regression: 1-port funnel overloaded; used to deadlock only for large txbuf AND large AFIFO (ring filled
    # with reserved flits). Old/new defaults and the one-parameter variants must all drain.
    for tag, kw in {"old": (8, 16, 4), "new": (64, 64, 8), "tx8": (8, 64, 8), "af16": (64, 16, 8), "rxq4": (64, 64, 4)}.items():
        dcases[f"dl_gate_{tag}"] = ["--route", "xy", "--d2d-ports", "1", "--d2d-txbuf", kw[0], "--afifo-depth", kw[1], "--d2d-rxq", kw[2]]
    for route, ports in (("yx", "full"), ("xy", "2")):
        dcases[f"nr_{route}_{ports}"] = ["--route", route, "--d2d-ports", ports, "--d2d-noreserve", "--watchdog", 4000]
    dcases["dl_xy_msg4"] = ["--route", "xy_yx", "--msg-flits", 4]
    dargs = ["--traffic", "cross", "--cross-frac", 1.0, "--inject-prob", 0.5, "--cycles", 3000, "--warmup", 500, "--drain", "--batch-ns", -1]
    with ThreadPoolExecutor(12) as pool:
        dres = dict(zip(dcases, pool.map(lambda k: go(exe, cfg, k, dargs + dcases[k]), dcases)))
    for k, (out, code, w) in dres.items():
        if k.startswith("nr_"):
            s = load(out / "summary.json")
            dl[k] = {"exit": code, "injected": s["injected"], "delivered": s["delivered"], "inflight": s["inflight_end"], "deadlock": s["deadlock"]}
            record(f"Info: {k} WITHOUT txbuf reservation", True, json.dumps(dl[k]))
            continue
        s = load(out / "summary.json")
        dl[k] = {"exit": code, "injected": s["injected"], "delivered": s["delivered"], "inflight": s["inflight_end"],
                 "conserved": s["conservation"]["ok"], "wall_s": round(w, 1), "util_max": round(s["d2d_util_max"], 3)}
        record(f"Deadlock-free drain {k} (overload p=0.5, 100% cross)", code == 0 and s["inflight_end"] == 0 and not s["deadlock"],
               json.dumps(dl[k]))
    extra["deadlock"] = dl

    # Smoke: cross-heavy open loop
    sm_cases = {}
    ALT_DEPTH = 16 if D2D["afifo_depth"] != 16 else 64  # a second, different credit depth
    for p in (0.02, 0.05, 0.1, 0.2):
        sm_cases[f"p{p}"] = ["--inject-prob", p]
        sm_cases[f"p{p}_alt"] = ["--inject-prob", p, "--afifo-depth", ALT_DEPTH]
    sargs = ["--traffic", "cross", "--cycles", 20000, "--warmup", 3000, "--drain", "--batch-ns", -1, "--inject-seed", 1]
    with ThreadPoolExecutor(8) as pool:
        sres = dict(zip(sm_cases, pool.map(lambda k: go(exe, cfg, "smoke_" + k, sargs + sm_cases[k]), sm_cases)))
    table = {}
    for k, (out, code, w) in sres.items():
        s = load(out / "summary.json")
        ap = float(k.split("_")[0][1:])
        depth = ALT_DEPTH if k.endswith("alt") else D2D["afifo_depth"]
        # Bound: cross flits/cycle per reticle F = 0.8*48*p (all cores offer); each reticle sends 1/3 of it to the H
        # neighbour, 1/3 to the V neighbour and 1/3 diagonal (H first, then V), so each of the H and V edges carries
        # 2F/3 per direction. Edge capacity = ports * min(bpc/64, credits/loop), loop = 1+lat+sync+ret.
        loop = 1 + LAT + SYNC + RET
        per_port = min(D2D["bpc"] / 64, depth / loop)
        F = 0.8 * 48 * ap
        cap_h, cap_v = 6 * per_port, 8 * per_port
        sat_p = min(cap_h, cap_v) / (2 / 3 * 0.8 * 48)
        table[k] = {"exit": code, "offered_flits_per_core_cycle": round(s["offered_flits_per_core_cycle"], 4),
                    "accepted_flits_per_core_cycle": round(s["accepted_flits_per_core_cycle"], 4),
                    "accepted_GBps": round(s["accepted_GBps"], 1), "cross_GBps": round(s["cross_GBps"], 1),
                    "avg_lat_ns": round(s["avg_lat_ns"], 1), "p99_lat_ns": round(s["p99_lat_ns"], 1),
                    "avg_lat_cross_ns": round(s["avg_lat_cross_ns"], 1), "p99_lat_cross_ns": round(s["p99_lat_cross_ns"], 1),
                    "d2d_util_avg": round(s["d2d_util_avg"], 3), "d2d_util_max": round(s["d2d_util_max"], 3),
                    "afifo_max": s["afifo_max"], "txbuf_max": s["txbuf_max"], "tx_stall_avg": round(s["tx_stall_frac_avg"], 3),
                    "dropped_msgs": s["dropped_msgs"], "drained": s["inflight_end"] == 0, "wall_s": round(w, 1),
                    "F_cross_flits_per_cycle_per_reticle": round(F, 2), "edge_cap_H_flits_per_cycle": round(cap_h, 2),
                    "edge_cap_V_flits_per_cycle": round(cap_v, 2), "sat_inject_prob_bound": round(sat_p, 4),
                    "afifo_depth": depth}
        record(f"Smoke cross-heavy {k}", code == 0 and s["inflight_end"] == 0 and s["conservation"]["ok"], json.dumps(table[k]))
    extra["smoke"] = table
    # Sanity: accepted throughput never exceeds offered, monotone, and saturates at/below the theoretical bound.
    for suf in ("", "_alt"):
        acc = [table[f"p{p}{suf}"]["accepted_flits_per_core_cycle"] for p in (0.02, 0.05, 0.1, 0.2)]
        offs = [table[f"p{p}{suf}"]["offered_flits_per_core_cycle"] for p in (0.02, 0.05, 0.1, 0.2)]
        sat = max(acc)
        bound = table["p0.2" + suf]["sat_inject_prob_bound"]
        # monotone within 5%, never above offered, no collapse beyond saturation, not above the edge bound (+3%)
        okm = (all(acc[i] <= acc[i + 1] * 1.05 for i in range(3)) and all(x <= o + 1e-3 for x, o in zip(acc, offs))
               and acc[3] >= 0.9 * sat and sat <= bound * 1.03)
        record(f"Smoke saturation sane ({'AFIFO ' + str(ALT_DEPTH) if suf else 'default AFIFO ' + str(D2D['afifo_depth'])})", okm, f"accepted/core/cycle {acc} edge bound {bound}")

    ok = all(r["pass"] for r in rows)
    VER.mkdir(parents=True, exist_ok=True)
    (VER / "wp2.json").write_text(json.dumps({"pass": ok, "rows": rows, **extra}, indent=2, default=str) + "\n")
    print("\nOVERALL", "PASS" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
