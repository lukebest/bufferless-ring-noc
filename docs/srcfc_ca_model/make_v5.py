#!/usr/bin/env python3
"""v5: few-core impact of the read window and the adaptive window -> docs/srcfc_ca_model/v5.json.  Plain python3, no simulation.

  python3 docs/srcfc_ca_model/make_v5.py          (env V5_OUT_ROOT / V5_JSON_DIR are test hooks)

Inputs (all 1 bottom + 6 top die, closed loop, 128 B bottom flit, real latency tables):
  out/noc_v5_few/<label>   few-core matrix (launcher deck_plan/v5_few.py; tag prefix = scene)
        labels  F1/F5: F?_uniform_read_<cfg>_s<order seed>     F2/F3/F4: F?_hotspot_read_f100n1_<cfg>_s<inject seed>
                F2w: F2w_hotspot_write_f100n1_<cfg>_s<inject seed>
  out/noc_v5_6die/<label>  8-scene matrix of the adaptive candidate(s) (same labels as v4: <scene>[_<pattern>]_<cfg>_s<seed>)
  docs/srcfc_ca_model/v4.json   off / srcfc / srcfc_w12 / dstwin12 cells of the 8 scenes (paired by seed)
  deck_plan/v5_rtt.json         unloaded read RTT (out/noc_v5_rtt/ha0_os1)
Makespan = C/out/phase_summary.csv row 0 makespan_ns.  Paired % = (sum(cfg)/sum(ref) - 1) * 100 over seeds both have.
A run counts only when C/summary.json exists, no abort_note and traffic.done == traffic.expected_txns.
"""
import csv
import datetime
import json
import os
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
OUT = Path(os.environ.get("V5_OUT_ROOT", REPO / "out"))
JSON_DIR = Path(os.environ.get("V5_JSON_DIR", HERE))
NOTES = Path("/home/lukeliu/.local/state/cursor/agent-stores/cursor_agent_stores/ec81e609-6167-4e47-a930-981edc36d8ee/files/deck_plan")
FEW_ROOT = OUT / "noc_v5_few"
AW_ROOT = OUT / "noc_v5_aw"                      # srcfc_aw: few-core (12 runs) + 8 scenes (21 runs)
AW2_ROOT = OUT / "noc_v5_aw22"                   # srcfc_aw2 (= + lookahead 16, winit 16)
PSW_ROOT = OUT / "noc_v6_full"                   # srcfc_psw: private + shared window, lookahead 4 (v6)
CFG_ROOT = {"srcfc_aw": AW_ROOT, "srcfc_aw2": AW2_ROOT, "srcfc_psw": PSW_ROOT}
SCREEN_ROOTS = {"noc_v5_scr1": ["B1", "B2", "B3", "B4", "B5", "B6"], "noc_v5_scr2": ["C1", "C2", "C3", "C4", "C5", "C6"],
                "noc_v5_scrw": ["W16", "W24", "W32"], "noc_v5_scrl": ["W12L", "AWL"], "noc_v5_scrd": ["D1", "D2", "D3"],
                "noc_v6_scr": ["P1", "P2", "P3", "P4", "P5", "P6"], "noc_v6_scr2": ["R1", "R2", "R3", "R4", "R6"],
                "noc_v6_scr3": ["T1", "T2", "T3"], "noc_v6_scr4": ["U1", "U2", "U3", "U4"]}
V4 = json.loads((HERE / "v4.json").read_text())

# few-core scenes: id -> (label prefix, scenario/pattern part, seeds, description, active ranks, op)
FEW = {
    "F1": ("F1_uniform_read", [0, 1], "1 核，均匀读（96 HA × 4 笔）", "0", "read"),
    "F2": ("F2_hotspot_read_f100n1", [1, 2], "1 核，全部读发往 1 个 HA（一条 Mux 链路）", "0", "read"),
    "F3": ("F3_hotspot_read_f100n1", [1, 2], "同一 top die 的 4 核，全部读发往 1 个 HA（共用一条链路）", "0,1,2,3", "read"),
    "F4": ("F4_hotspot_read_f100n1", [1, 2], "4 个 top die 各 1 核，全部读发往 1 个 HA（HA 受限）", "0,10,20,30", "read"),
    "F5": ("F5_uniform_read", [0, 1], "同一 top die 的 10 核，均匀读", "0,1,2,3,4,5,6,7,8,9", "read"),
    "F2w": ("F2w_hotspot_write_f100n1", [1, 2], "1 核，全部写发往 1 个 HA", "0", "write"),
}
FEW_CFGS = ["off", "srcfc", "srcfc_w12", "dstwin12", "A1", "A2", "A3", "A4", "srcfc_aw", "srcfc_aw2", "srcfc_psw"]
FEW_DESC = {
    "off": "无控制", "srcfc": "srcfc", "srcfc_w12": "srcfc + 读窗口 W=12", "dstwin12": "读窗口 W=12（无 srcfc）",
    "A1": "srcfc + 自适应窗口：RTT 阈值 300 ns，初值 12，上限 512",
    "A2": "A1，窗口上限 64",
    "A3": "srcfc + 自适应窗口：RTT 阈值 260 ns，初值 12，上限 64",
    "A4": "A3，初值 32",
    "srcfc_aw": "srcfc + 自适应窗口：RTT 阈值 400 ns，砍窗 md_shift 3，加窗 ai_shift 2，初值 12，上限 64",
    "srcfc_aw2": "srcfc_aw 改初值 16，并加 16 深前瞻发射",
    "srcfc_psw": "srcfc + 私有窗口 12 / 共享池 12，epoch 128 ns 本地拥塞判定（k=4，迟滞 2），4 深前瞻发射",
}
ALW_CONF = {  # exact parameters of the adaptive configs (v5_few.py)
    "A1": dict(sig="rtt", rtt_ns=300, md_shift=2, ai_shift=2, winit=12, wmax=512),
    "A2": dict(sig="rtt", rtt_ns=300, md_shift=2, ai_shift=2, winit=12, wmax=64),
    "A3": dict(sig="rtt", rtt_ns=260, md_shift=2, ai_shift=2, winit=12, wmax=64),
    "A4": dict(sig="rtt", rtt_ns=260, md_shift=2, ai_shift=2, winit=32, wmax=64),
    "srcfc_aw": dict(sig="rtt", rtt_ns=400, md_shift=3, ai_shift=2, winit=12, wmax=64, lookahead=0),
    "srcfc_aw2": dict(sig="rtt", rtt_ns=400, md_shift=3, ai_shift=2, winit=16, wmax=64, lookahead=16),
    "srcfc_psw": dict(sig="psw", priv=12, pool=12, epoch_ns=128, k=4, kshift=0, hyst=2, halve=0, selfc=0, lookahead=4),
}
SCENE8 = {  # id -> (scenario, pattern, expected seeds)
    "UR": ("uniform_read", None, [0, 1, 2]), "UW": ("uniform_write", None, [0, 1, 2]),
    "HR1": ("hotspot_read", "f25n6", [1, 2, 3]), "HR2": ("hotspot_read", "f50n6", [1, 2, 3]),
    "HR3": ("hotspot_read", "f50n2", [1, 2, 3]),
    "HW1": ("hotspot_write", "f25n6", [1, 2]), "HW2": ("hotspot_write", "f50n6", [1, 2]),
    "HW3": ("hotspot_write", "f50n2", [1, 2]),
}


def read_run(d):
    """-> (status, makespan_ns, bytes, summary dict)"""
    d = Path(d)
    sj = d / "C" / "summary.json"
    if not sj.exists():
        return "missing", None, None, None
    s = json.loads(sj.read_text())
    tr = s.get("traffic") or {}
    if s.get("abort_note"):
        return "aborted", None, None, s
    if tr.get("done") != tr.get("expected_txns") or not tr.get("expected_txns"):
        return "incomplete", None, None, s
    ps = d / "C" / "out" / "phase_summary.csv"
    if not ps.exists():
        return "no_phase_summary", None, None, s
    rows = list(csv.DictReader(ps.open()))
    return "ok", float(rows[0]["makespan_ns"]), tr.get("bytes"), s


def paired(cfg_by_seed, ref_by_seed):
    seeds = sorted(set(cfg_by_seed) & set(ref_by_seed), key=int)
    if not seeds:
        return None
    sc = sum(cfg_by_seed[s] for s in seeds)
    sr = sum(ref_by_seed[s] for s in seeds)
    per = {s: (cfg_by_seed[s] / ref_by_seed[s] - 1) * 100 for s in seeds}
    return {"n": len(seeds), "mean_pct": (sc / sr - 1) * 100, "worst_pct": max(per.values()), "best_pct": min(per.values()),
            "per_seed_pct": per}


def alw_stats(s):
    a = (s or {}).get("alw") or {}
    keep = ("issues", "samples", "congested", "cuts", "probes", "probes_over", "w_issue_mean", "w_min_seen", "w_max_seen",
            "w_final_mean", "w_final_min", "w_final_max", "rtt_ns",
            "psw_borrow_issues", "psw_link_epochs", "psw_cong_epochs", "psw_pool_max")
    return {k: a[k] for k in keep if k in a}


def few_core():
    cells, issues = {}, []
    for sid, (prefix, seeds, desc, ranks, op) in FEW.items():
        cells[sid] = {}
        for cfg in FEW_CFGS:
            by_seed, st, extra = {}, {}, {}
            nbytes = None
            for sd in seeds:
                status, ms, nb, s = read_run(CFG_ROOT.get(cfg, FEW_ROOT) / f"{prefix}_{cfg}_s{sd}")
                st[str(sd)] = status
                if status == "ok":
                    by_seed[str(sd)] = ms
                    nbytes = nb
                    if cfg.startswith("A") or cfg in CFG_ROOT:
                        extra[str(sd)] = alw_stats(s)
                elif status != "missing":
                    issues.append(f"{sid}/{cfg}/s{sd}: {status}")
            mean = sum(by_seed.values()) / len(by_seed) if by_seed else None
            cells[sid][cfg] = {"seeds": by_seed, "status": st, "n": len(by_seed), "expected_n": len(seeds),
                               "mean_ns": mean, "bytes": nbytes, "gbps": (nbytes / mean) if (mean and nbytes) else None,
                               "alw": extra or None}
        for cfg in FEW_CFGS:
            c = cells[sid][cfg]
            for ref in ("off", "srcfc", "srcfc_w12"):
                c["vs_" + ref] = paired(c["seeds"], cells[sid][ref]["seeds"]) if cfg != ref else None
    return cells, issues


def eight_scene(names):
    """8-scene cells of the adaptive candidates, paired by seed with the v4 cells."""
    cells, issues = {}, []
    for sid, (scenario, pat, seeds) in SCENE8.items():
        cells[sid] = {}
        for nm in names:
            by_seed = {}
            for sd in seeds:
                lab = f"{scenario}_{nm}_s{sd}" if pat is None else f"{scenario}_{pat}_{nm}_s{sd}"
                status, ms, nb, s = read_run(CFG_ROOT[nm] / lab)
                if status == "ok":
                    by_seed[str(sd)] = ms
                elif status != "missing":
                    issues.append(f"{sid}/{nm}/s{sd}: {status}")
            bound = V4["scenes"][sid]["bound_ns"]
            mean = sum(by_seed.values()) / len(by_seed) if by_seed else None
            ref = {k: {s: v for s, v in V4["cells"][sid][k]["seeds"].items()} for k in ("off", "srcfc", "srcfc_w12")}
            cells[sid][nm] = {"seeds": by_seed, "n": len(by_seed), "expected_n": len(seeds), "mean_ns": mean,
                              "mean_over_bound": (mean / bound) if mean else None,
                              "vs_off": paired(by_seed, ref["off"]), "vs_srcfc": paired(by_seed, ref["srcfc"]),
                              "vs_srcfc_w12": paired(by_seed, ref["srcfc_w12"])}
    return cells, issues


SCREEN_CFG = {
    "B1": "rtt 400, md 2, ai_shift 2", "B2": "rtt 400, md 3, ai_shift 2 (= srcfc_aw)", "B3": "rtt 400, md 3, ai_shift 1",
    "B4": "rtt 500, md 3, ai_shift 1", "B5": "rtt 400, md 3, ai_shift 2, wmin 8", "B6": "rtt 300, md 3, ai_shift 1, wmin 8",
    "C1": "share, rtt 300, frac 0.5", "C2": "share, rtt 260, frac 0.5", "C3": "share, rtt 400, frac 0.5",
    "C4": "share, rtt 300, frac 1.0", "C5": "share, rtt 300, frac 0.5, md 3, ai_shift 1", "C6": "share, rtt 200, frac 0.5",
    "W16": "static W=16", "W24": "static W=24", "W32": "static W=32",
    "W12L": "static W=12 + lookahead 16", "AWL": "srcfc_aw + lookahead 16",
    "D1": "aw, winit 16, lookahead 16 (= srcfc_aw2)", "D2": "aw, winit 20, lookahead 16", "D3": "aw, winit 16, ai_shift 1, lookahead 16",
    "P1": "psw P12 S12 ep256 k2", "P2": "psw P12 S12 ep256 k2 halve", "P3": "psw P12 S12 ep512 k1", "P4": "psw P10 S14 ep256 k2",
    "P5": "psw P12 S16 ep256 k2", "P6": "psw P8 S24 ep256 k2",
    "R1": "psw P12 S12 ep256 k2 self64 m1", "R2": "psw P12 S12 ep256 k2 self64 m2", "R3": "psw P8 S24 ep256 k2 self64 m1",
    "R4": "psw P12 S12 ep128 k4 self32 m1", "R6": "psw P8 S24 ep128 k4 self32 m1",
    "T1": "psw P12 S12 ep128 k4 self32 m1 hyst2", "T2": "psw P12 S12 ep128 k3 self32 m1 hyst2", "T3": "psw P10 S14 ep128 k4 self32 m1 hyst2",
    "U1": "psw P12 S12 ep128 k4 hyst2 + lookahead 4 (= srcfc_psw)", "U2": "psw P12 S12 ep128 k4 hyst2 + lookahead 8",
    "U3": "psw P12 S12 ep128 k4 hyst2", "U4": "psw P12 S12 ep128 k4 + lookahead 4",
}
SCREEN_SCENES = {"F1": ("F1_uniform_read", [0, 1]), "F2": ("F2_hotspot_read_f100n1", [1, 2]), "F3": ("F3_hotspot_read_f100n1", [1, 2]),
                 "F5": ("F5_uniform_read", [0, 1]), "HR2": ("hotspot_read_f50n6", [1]), "UR": ("uniform_read", [0])}
SCREEN_OFF_ROOT = {"HR2": OUT / "noc_v4_6die_v4", "UR": OUT / "noc_v4_6die_v4"}   # many-core screen scenes: off from the v4 matrix
SCREEN_REFS = {"srcfc_w12": FEW_ROOT, "srcfc_aw": AW_ROOT}


def screen():
    """Adaptive / static-window parameter screens on the few-core scenes: per seed % vs the off run of the same seed
    (seeds that were not run are simply absent)."""
    out = {}
    for sc, (pfx, seeds) in SCREEN_SCENES.items():
        offs = {sd: read_run(SCREEN_OFF_ROOT.get(sc, FEW_ROOT) / f"{pfx}_off_s{sd}")[1] for sd in seeds}
        targets = [(n, OUT / root) for root, names in SCREEN_ROOTS.items() for n in names]
        targets += [(n, r) for n, r in SCREEN_REFS.items()]
        for n, root in targets:
            per, nss = {}, {}
            for sd in seeds:
                ms = read_run(root / f"{pfx}_{n}_s{sd}")[1]
                if ms and offs.get(sd):
                    per[str(sd)] = (ms / offs[sd] - 1) * 100
                    nss[str(sd)] = ms
            if per:
                e = out.setdefault(n, {"desc": SCREEN_CFG.get(n, n), "scenes": {}})
                e["scenes"][sc] = {"per_seed_pct": per, "mean_pct": sum(per.values()) / len(per), "ns": nss}
    return out


def main():
    rtt = json.loads((NOTES / "v5_rtt.json").read_text()) if (NOTES / "v5_rtt.json").exists() else {}
    few, few_issues = few_core()
    names = [n for n in os.environ.get("V5_EIGHT", "srcfc_aw,srcfc_aw2,srcfc_psw").split(",") if n]
    eight, eight_issues = eight_scene(names) if AW_ROOT.exists() else ({}, [])
    done_few = sum(c["n"] for s in few.values() for c in s.values())
    want_few = sum(c["expected_n"] for s in few.values() for c in s.values())
    out = {
        "generated": datetime.datetime.now().isoformat(timespec="seconds"),
        "system": "1 bottom + 6 top die, closed loop, bottom flit 128 B, real latency tables",
        "unloaded_rtt_ns": rtt.get("unloaded_rtt_ns"), "a3_rtt_ns": rtt.get("a3_rtt_ns"),
        "few_scenes": {k: {"desc": v[2], "active_ranks": v[3], "op": v[4], "seeds": v[1]} for k, v in FEW.items()},
        "few_cfgs": FEW_CFGS, "few_cfg_desc": FEW_DESC, "alw_conf": ALW_CONF,
        "few": few, "eight": eight, "eight_names": names, "screen": screen(),
        "completeness": {"few_done": done_few, "few_expected": want_few, "issues": few_issues + eight_issues},
    }
    (JSON_DIR / "v5.json").write_text(json.dumps(out, indent=1) + "\n")
    print(f"few-core {done_few}/{want_few}; eight-scene cells: " +
          str(sum(c["n"] for s in eight.values() for c in s.values())) + "; issues:", len(few_issues + eight_issues))


if __name__ == "__main__":
    main()
