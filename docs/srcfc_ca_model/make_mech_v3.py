#!/usr/bin/env python3
"""mech_v3.json: counters for the collapse-mechanism and Little's-law slides, from out/noc_load_curve_hw_v3.

Plain python (no matplotlib, no simulation).  Reads per run:
  C/summary.json            goodput, avg_latency, traffic.{offered,accepted,done,blocked}, mux_links[].delivered
  C/out/cycles.csv          time series every 200 ticks (0.2 ns/tick): accepted, bytes (cumulative), live (= accepted - done)
  C/out/ring_occ.csv        end-of-run snapshot: flits on each ring segment and their eject_failed_times
  C/out/debug_hold.txt      end-of-run snapshot: ha_tracked (sum over 192 HAs), NI input buffers
  C/out/ha_counts.csv       per-HA rx_req
  C/out/aic_counts.csv      per-AIC-port Req credit (credit_req)
Channel index in ring_occ.csv: 0 Req, 1 Rsp, 2 Snp, 3 Dat (chi_interface::EChannelType); dies 0 and 7 are bottom dies.
Env: V3_OUT_ROOT (default <repo>/out), V3_JSON_DIR (default this dir).
"""
import csv
import json
import os
import statistics
from collections import defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
OUT_ROOT = Path(os.environ.get("V3_OUT_ROOT", REPO / "out"))
JSON_DIR = Path(os.environ.get("V3_JSON_DIR", HERE))
ROOT = OUT_ROOT / "noc_load_curve_hw_v3"
TICK_NS = 0.2
RUN_NS = 40000.0          # 200000 ticks * 0.2 ns (summary.json g_soc_time)
WIN_NS = 1000.0           # time-series window
CH = ["Req", "Rsp", "Snp", "Dat"]
BOTTOM = (0, 7)
RUNS = {                  # key -> directory name
    "ur_p16": "read_p0.0625", "ur_p8": "read_p0.125", "ur_p1": "read_p1",
    "uw_p16": "write_p0.0625", "uw_p1": "write_p1",
    "hr_p64": "hotspot_read_p0.015625", "hr_p32": "hotspot_read_p0.03125", "hr_p1": "hotspot_read_p1",
    "hw_p64": "hotspot_write_p0.015625", "hw_p1": "hotspot_write_p1",
}


def one(name):
    d = ROOT / name / "C"
    s = json.loads((d / "summary.json").read_text())
    t = s["traffic"]
    links = sorted(x["delivered"] / RUN_NS for x in s["mux_links"])
    r = {
        "dir": f"out/noc_load_curve_hw_v3/{name}",
        "goodput": s["goodput"], "avg_latency": s["avg_latency"], "offered_rate": s["offered_rate"],
        "txn_offered": s["offered"], "txn_accepted": t["accepted"], "txn_done": t["done"],
        "accept_frac": t["accepted"] / s["offered"],
        "mux_msg_per_ns": sum(links),                       # all channels, all 96 links, whole run / 40000 ns
        "mux_link_min": links[0], "mux_link_med": statistics.median(links), "mux_link_max": links[-1],
        "mux_links": len(links),
    }
    # ---- end-of-run ring snapshot
    ring = defaultdict(lambda: [0, 0])
    for row in csv.DictReader(open(d / "out" / "ring_occ.csv")):
        k = ("bot" if int(row["die"]) in BOTTOM else "top") + "_" + CH[int(row["channel"])]
        ring[k][0] += int(row["highway"])
        ring[k][1] += int(row["eject_fail"])
    r["ring"] = {k: {"flits": v[0], "eject_fail_per_flit": (v[1] / v[0] if v[0] else 0.0)} for k, v in ring.items()}
    # ---- debug_hold.txt: ha_tracked, NI buffers
    hold = (d / "out" / "debug_hold.txt").read_text().split("\n")
    for line in hold:
        if line.startswith("ha_rx "):
            p = line.split()
            r["ha_rx_total"] = int(p[1]); r["ha_tracked_total"] = int(p[3])
        if line.startswith("valid_hw "):
            p = line.split()
            r["valid_hw"] = int(p[1]); r["valid_ni"] = int(p[3])
    ni = defaultdict(int)
    n_full = 0
    for line in hold:
        if line.startswith("ni "):
            p = line.split()
            nm, inn = p[1], int(p[2][3:])
            ch = "Req" if "Req" in nm else "Dat" if "Dat" in nm else "Rsp" if "Rsp" in nm else "?"
            ni[("top" if nm.startswith("top") else "bot") + "_" + ch + "_in"] += inn
            if nm.startswith("top") and ch == "Req" and "_Ni_2" in nm and inn >= 12:
                n_full += 1
    r["ni_in_flits"] = dict(ni)
    r["top_req_ni2_full_count"] = n_full
    ha = [int(x["rx_req"]) for x in csv.DictReader(open(d / "out" / "ha_counts.csv"))]
    r["ha_rx_req_min"], r["ha_rx_req_max"], r["ha_n"] = min(ha), max(ha), len(ha)
    ac = [x for x in csv.DictReader(open(d / "out" / "aic_counts.csv")) if int(x["tx_req"]) > 0]
    r["aic_ports_sending"] = len(ac)
    r["aic_ports_req_credit0"] = sum(1 for x in ac if int(x["credit_req"]) == 0)
    # ---- time series
    cyc = list(csv.DictReader(open(d / "out" / "cycles.csv")))
    tk = [int(x["cycle"]) for x in cyc]
    by = [int(x["bytes"]) for x in cyc]
    lv = [int(x["live"]) for x in cyc]
    step = int(WIN_NS / TICK_NS)
    ts = []
    for i0 in range(0, int(RUN_NS / TICK_NS), step):
        i1 = i0 + step
        # cumulative bytes at tick i0, i1 by interpolation-free lookup (samples every 200 ticks; i0, i1 multiples of 200)
        def at(tick):
            return by[min(range(len(tk)), key=lambda j: abs(tk[j] - max(tick, 1)))] if tick > 0 else 0
        b0, b1 = at(i0), at(i1)
        win_live = [lv[j] for j in range(len(tk)) if i0 < tk[j] <= i1]
        ts.append({"t_ns": (i0 + i1) / 2 * TICK_NS, "goodput": (b1 - b0) / WIN_NS,
                   "live_mean": sum(win_live) / len(win_live) if win_live else None,
                   "live_max": max(win_live) if win_live else None})
    r["series"] = ts
    r["live_max"] = max(lv)
    r["live_max_t_ns"] = tk[lv.index(max(lv))] * TICK_NS
    # mean in-flight over the goodput window (20%-90% of the run), for the Little check
    sel = [lv[j] for j in range(len(tk)) if 0.2 * 200000 <= tk[j] <= 0.9 * 200000]
    r["live_mean_20_90"] = sum(sel) / len(sel)
    r["little_check_txns"] = s["goodput"] * s["avg_latency"] / 512.0
    return r


def main():
    out = {"source": "out/noc_load_curve_hw_v3", "run_ns": RUN_NS, "window_ns": WIN_NS,
           "channel_index": CH, "bottom_dies": list(BOTTOM), "runs": {}}
    missing = []
    for k, name in RUNS.items():
        try:
            out["runs"][k] = one(name)
        except FileNotFoundError as e:
            missing.append(f"{k}: {e}")
    out["missing"] = missing
    out["note"] = ("ring / NI / tracker numbers are end-of-run snapshots (tick 200000); mux_msg_per_ns = sum of "
                   "delivered over the 96 Mux links / 40000 ns (Req + Rsp + Dat messages, 64 B beats); "
                   "live = accepted - completed transactions.")
    (JSON_DIR / "mech_v3.json").write_text(json.dumps(out, indent=1))
    for k, r in out["runs"].items():
        print(f"{k:7s} goodput {r['goodput']:8.1f} lat {r['avg_latency']:7.1f} mux {r['mux_msg_per_ns']:6.1f} "
              f"live_max {r['live_max']} @ {r['live_max_t_ns']:.0f} ns  live20-90 {r['live_mean_20_90']:.0f} "
              f"little {r['little_check_txns']:.0f}")
    if missing:
        print("MISSING", missing)


if __name__ == "__main__":
    main()
