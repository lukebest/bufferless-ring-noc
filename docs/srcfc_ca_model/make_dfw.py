#!/usr/bin/env python3
"""Result tables and dfw.json for srcfc_dfw_design.md.

Reads the cell directories of the data-flow study (out/nfc_base, out/nfc_final, out/nfc_rsel, out/nfc_screen,
out/nfc_hbm0, out/nfc_hbm200, out/nfc_final_8s, out/nfc_final_few) and the srcfc_pcb references
(out/rwc_full_8s, out/rwc_full_few, docs/srcfc_ca_model/v4.json / v5.json). Prints the markdown tables used
in the design doc and writes docs/srcfc_ca_model/dfw.json.

    python3 docs/srcfc_ca_model/make_dfw.py
"""
import json
import os
import sys

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
sys.path.insert(0, os.path.join(REPO, "out", "nfc_tools"))
import ana  # noqa: E402

OUT = os.path.join(REPO, "out")
BOUNDS = json.load(open(os.path.join(OUT, "nfc_tools", "bounds.json")))
FLOW_U = ["mc_rw", "mc_rw128", "mc_rw64", "l2_rw", "l2_rw128", "l15_rd", "l15_rd64", "l2_rd", "l2_rd128",
          "mc_hbmrd", "mc_l2wr", "md_hbmwr"]
FLOW_H = ["mc_rw_hs", "mc_rw128_hs", "mc_rw64_hs", "l2_rw_hs", "l2_rw128_hs", "l2_rd_hs", "l2_rd128_hs",
          "mc_hbmrd_hs", "mc_l2wr_hs", "md_hbmwr_hs"]
REFS = ["off", "srcfc", "pcb"]
CFGS = ["off", "srcfc", "pcb", "srcfc_w12", "dfw"]


def cell_key(scene):
    return scene.replace("_hs", "_hs_f50n6") if scene.endswith("_hs") else scene


def table_for(cells, scenes, cfgs, refs):
    out = {}
    for sc in scenes:
        by = cells.get(cell_key(sc), {})
        row = {}
        for cfg in cfgs:
            if cfg not in by:
                continue
            ms = [v["ms"] for v in by[cfg].values()]
            ent = {"mean_ns": sum(ms) / len(ms), "n": len(ms),
                   "seeds": {str(s): v["ms"] for s, v in sorted(by[cfg].items())}}
            b = BOUNDS.get(sc)
            if b:
                ent["over_bound_rtt"] = ent["mean_ns"] / b["bound_rtt_ns"]
            for r in refs:
                if r != cfg and r in by:
                    p = ana.paired(by[cfg], by[r])
                    if p:
                        ent["vs_" + r] = p
            row[cfg] = ent
        out[sc] = row
    return out


def pct(p):
    return f"{p['mean']:+.1f} / {p['worst']:+.1f}" if p else "—"


def flow_md(tab, title):
    print(f"\n### {title}\n")
    print("| 场景 | 下限+RTT0 ns | off ns（×下限） | srcfc | pcb | **dfw 对 off** | dfw 对 srcfc | dfw 对 pcb | dfw ×下限 |")
    print("| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |")
    for sc, row in tab.items():
        b = BOUNDS[sc]["bound_rtt_ns"]
        off = row.get("off")
        d = row.get("dfw", {})
        line = f"| {sc} | {b:,.0f} | {off['mean_ns']:,.0f}（{off['mean_ns'] / b:.2f}） |" if off else f"| {sc} | {b:,.0f} | — |"
        for c in ("srcfc", "pcb"):
            e = row.get(c)
            line += f" {e['vs_off']['mean']:+.1f} |" if e and "vs_off" in e else " — |"
        line += f" **{pct(d.get('vs_off'))}** | {pct(d.get('vs_srcfc'))} | {pct(d.get('vs_pcb'))} |"
        line += f" {d['over_bound_rtt']:.2f} |" if "over_bound_rtt" in d else " — |"
        print(line)


def misses(tab):
    out = []
    for sc, row in tab.items():
        d = row.get("dfw", {})
        for r in ("off", "srcfc"):
            p = d.get("vs_" + r)
            if p and (p["mean"] > 0 or p["worst"] > 3):
                out.append({"scene": sc, "ref": r, "mean": p["mean"], "worst": p["worst"]})
    return out


def hbm_tables():
    res = {}
    base, _ = ana.load([os.path.join(OUT, d) for d in ("nfc_base", "nfc_final")])
    for lat, roots in (("0", ["nfc_hbm0"]), ("100", None), ("200", ["nfc_hbm200"])):
        cells = base if roots is None else ana.load([os.path.join(OUT, d) for d in roots])[0]
        lat_res = {}
        for sc in ("mc_rw", "mc_hbmrd", "mc_l2wr", "md_hbmwr"):
            by = cells.get(sc, {})
            off = by.get("off", {}).get(0)
            if not off:
                continue
            ent = {"off_ns": off["ms"]}
            for c in ("srcfc", "pcb", "dfw"):
                v = by.get(c, {}).get(0)
                if v:
                    ent[c + "_vs_off"] = 100 * (v["ms"] / off["ms"] - 1)
                    if c == "dfw":
                        for r in ("srcfc", "pcb"):
                            rv = by.get(r, {}).get(0)
                            if rv:
                                ent["dfw_vs_" + r] = 100 * (v["ms"] / rv["ms"] - 1)
            lat_res[sc] = ent
        res[lat] = lat_res
    print("\n### HBM 延迟敏感性（种子 0，对 off 的 %）\n")
    print("| HBM 延迟 | 场景 | off ns | srcfc | pcb | **dfw** | dfw 对 srcfc | dfw 对 pcb |")
    print("| ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: |")
    for lat, rows in res.items():
        for sc, e in rows.items():
            f = lambda k: f"{e[k]:+.1f}" if k in e else "—"  # noqa: E731
            print(f"| {lat} ns | {sc} | {e['off_ns']:,.0f} | {f('srcfc_vs_off')} | {f('pcb_vs_off')} | "
                  f"**{f('dfw_vs_off')}** | {f('dfw_vs_srcfc')} | {f('dfw_vs_pcb')} |")
    cells = ana.load([os.path.join(OUT, "nfc_hbm200")])[0]
    print("\n200 ns 下欠读阈值随 RTT 放大（种子 0，对 off 的 %）：\n")
    print("| t1 / t2 / t3 | mc_hbmrd | mc_rw |")
    print("| --- | ---: | ---: |")
    res["200_retune"] = {}
    for cfg, label in (("dfw", "40 / 64 / 128（定稿）"), ("tH60", "60 / 96 / 192（×1.5）"),
                       ("tH80", "80 / 128 / 256（×2）")):
        r = {sc: 100 * (cells[sc][cfg][0]["ms"] / cells[sc]["off"][0]["ms"] - 1) for sc in ("mc_hbmrd", "mc_rw")}
        res["200_retune"][cfg] = r
        print(f"| {label} | {r['mc_hbmrd']:+.1f} | {r['mc_rw']:+.1f} |")
    return res


def hs_attrib():
    cells = ana.load([os.path.join(OUT, d) for d in ("nfc_base", "nfc_hs")])[0]
    res = {}
    print("\n### hotspot 残差归因（inject 种子 1/2/3，对 off 的 mean / worst %）\n")
    print("| 场景 | dfw | 去掉写窗口 | wbusy 128 | wtot 768 | 前瞻 8 |")
    print("| --- | ---: | ---: | ---: | ---: | ---: |")
    for sc in ("mc_l2wr_hs", "md_hbmwr_hs", "l2_rw128_hs", "mc_rw128_hs"):
        by = cells.get(cell_key(sc), {})
        r = {c: ana.paired(by[c], by["off"]) for c in ("dfw2", "ww0", "h1", "h2", "h3") if c in by}
        res[sc] = r
        print(f"| {sc} | " + " | ".join(pct(r.get(c)) for c in ("dfw2", "ww0", "h1", "h2", "h3")) + " |")
    return res


V4 = json.load(open(os.path.join(REPO, "docs", "srcfc_ca_model", "v4.json")))["cells"]
V5 = json.load(open(os.path.join(REPO, "docs", "srcfc_ca_model", "v5.json")))["few"]
OLD8 = {"UR": ("UR", ""), "UW": ("UW", ""), "HR1": ("hotspot_read", "f25n6"), "HR2": ("hotspot_read", "f50n6"),
        "HR3": ("hotspot_read", "f50n2"), "HW1": ("hotspot_write", "f25n6"), "HW2": ("hotspot_write", "f50n6"),
        "HW3": ("hotspot_write", "f50n2")}
FEW = {"F1": "F1:UR", "F2": "F2:hotspot_read_f100n1", "F3": "F3:hotspot_read_f100n1",
       "F4": "F4:hotspot_read_f100n1", "F5": "F5:UR", "F2w": "F2w:hotspot_write_f100n1"}


def ref_seeds(name, cfg):
    if name in V4:
        return {int(k): v for k, v in V4[name][cfg]["seeds"].items()}
    return {int(k): v for k, v in V5[name][cfg]["seeds"].items()}


def old_tables():
    cells, _ = ana.load([os.path.join(OUT, d) for d in ("rwc_full_8s", "rwc_full_few", "nfc_final_8s",
                                                        "nfc_final_few")])
    res = {}
    for name, key in list(OLD8.items()) + list(FEW.items()):
        sc = key if name in FEW else (key[0] + ("_" + key[1] if key[1] else ""))
        by = cells.get(sc, {})
        dfw = by.get("dfw")
        if not dfw:
            continue
        ent = {"dfw_seeds": {str(s): v["ms"] for s, v in sorted(dfw.items())}}
        for r in ("off", "srcfc"):
            rs = ref_seeds(name, r)
            seeds = sorted(set(rs) & set(dfw))
            d = [100 * (dfw[s]["ms"] / rs[s] - 1) for s in seeds]
            if d:
                ent["vs_" + r] = {"mean": sum(d) / len(d), "worst": max(d), "n": len(d)}
        if "pcb" in by:
            p = ana.paired(dfw, by["pcb"])
            if p:
                ent["vs_pcb"] = p
            rs = ref_seeds(name, "off")
            seeds = sorted(set(rs) & set(by["pcb"]))
            d = [100 * (by["pcb"][s]["ms"] / rs[s] - 1) for s in seeds]
            if d:
                ent["pcb_vs_off"] = sum(d) / len(d)
        res[name] = ent
    print("\n### 旧 8 场景 + 少核（旧口径：HA 直接服务，不含 L2/HBM 模型；8 场景 n=3，少核 n=2）\n")
    print("| 场景 | pcb 对 off | **dfw 对 off** | dfw 对 srcfc | dfw 对 pcb |")
    print("| --- | ---: | ---: | ---: | ---: |")
    for name, e in res.items():
        po = f"{e['pcb_vs_off']:+.1f}" if "pcb_vs_off" in e else "—"
        print(f"| {name} | {po} | **{pct(e.get('vs_off'))}** | {pct(e.get('vs_srcfc'))} | {pct(e.get('vs_pcb'))} |")
    return res


def bl(n):
    return int(n).bit_length()


def area():
    """Area proxy, deck / out/rwc_tools/area.md rules: 1 + new state bits / 1e5, 120 cores, 96 3DIO links,
    width = bit_length(max value), a comparator counts the width of the register it compares, the lookahead
    queue is 2 ports x entries x 7 bit HA id, threshold constants and the HA->link table are not counted.
    The off base has no srcfc state (srcfc's 46 bit/core are not needed and not subtracted)."""
    P, S, PW, WTOT, WBUSY, LWIN, LFLOOR, LPOOL, LOOK = 24, 192, 32, 384, 64, 32, 3, 36, 16
    rd_cnt = bl(P + S)                 # read beats in flight per link
    wr_cnt = bl(WTOT)                  # write beats per link (a borrow can put all of wtot on one link)
    lo_cnt = bl(LWIN + 8 - 1)          # L1.5 beats per link group (last issue may overshoot by one 512 B read)
    wq_cnt = bl(256 * 8)               # unsent write beats per core (256 writes x 8 beats)
    rows = [
        ("读：在途拍数 / 链路", rd_cnt, 8), ("读：hold 计数（装 4）", 3, 8), ("读：P / S 寄存器", bl(P) + bl(S), 1),
        ("读：在途 < P 比较", rd_cnt, 8), ("读：池计数 + 池 < S 比较", 2 * bl(S), 1), ("读：预分频 ÷48", 6, 1),
        ("写：在途拍数 / 链路", wr_cnt, 8), ("写：在途 < P_w 比较", wr_cnt, 8), ("写：P_w 寄存器", bl(PW), 1),
        ("写：全链路总在途 + wtot 寄存器 + 比较", 3 * wr_cnt, 1),
        ("写：未发出拍数 + wbusy 寄存器 + 比较", wq_cnt + bl(WBUSY) + wq_cnt, 1),
        ("L1.5：在途拍数 / 链路组", lo_cnt, 8), ("L1.5：在途 < lwin 比较", lo_cnt, 8),
        ("L1.5：lwin + lfloor 寄存器", bl(LWIN) + bl(LFLOOR), 1),
        ("L1.5：池计数 + lpool 寄存器 + 比较", 3 * bl(LPOOL + 8), 1),
        (f"前瞻队列 2 端口 × {LOOK} 项（HA 编号）", 7, 2 * LOOK),
    ]
    core = sum(w * n for _, w, n in rows)
    dio = 96 * (12 + 9)
    total = 120 * core + dio
    res = {"rows": [{"field": f, "bits": w, "count": n, "per_core": w * n} for f, w, n in rows],
           "per_core_bits": core, "dio_bits": dio, "total_bits": total, "proxy": 1 + total / 1e5,
           "vs_srcfc": 1 + total / 1e5 - 1.0552, "pcb_proxy": 1.2938}
    print("\n### 面积代理（120 核 + 96 条 3DIO 链路）\n")
    print("| 字段 | 位宽 | 数量 | 每核 bit |")
    print("| --- | ---: | ---: | ---: |")
    for f, w, n in rows:
        print(f"| {f} | {w} | ×{n} | {w * n} |")
    print(f"| AIC 合计 | | | {core} |")
    print(f"\n3DIO {dio} bit（96 × 21，与 pcb 相同），新增 {total:,} 位，面积代理 {res['proxy']:.4f}，"
          f"对 srcfc {res['vs_srcfc']:+.4f}，对 pcb {res['proxy'] - 1.2938:+.4f}。")
    return res


L15_SWEEP = [("dfw1", "lwin 32, lfloor 2（第一版）"), ("f1", "lwin 32, lfloor 1"), ("f4", "lwin 32, lfloor 4"),
             ("dL4", "第一版 + 前瞻 4"), ("La", "lwin 24, lfloor 2, lpool 24"), ("Lb", "lwin 32, lfloor 2, lpool 32"),
             ("dfw", "**lwin 32, lfloor 3, lpool 36（定稿）**"), ("pOff4", "pcb 窗口放到 off 底座, 前瞻 4"),
             ("pOff16", "pcb 窗口放到 off 底座, 前瞻 16"), ("pS16", "pcb, 前瞻 16")]


def l15_sweep(cells):
    res = {}
    print("\n### L1.5 窗口筛选（n=3，order 种子 0/1/2，对 off 的 mean / worst %）\n")
    print("| 配置 | l15_rd64 | l15_rd64 对 srcfc | l15_rd | l15_rd 对 srcfc |")
    print("| --- | ---: | ---: | ---: | ---: |")
    for cfg, label in L15_SWEEP:
        r = {}
        for sc in ("l15_rd64", "l15_rd"):
            by = cells.get(sc, {})
            if cfg in by:
                r[sc] = {ref: ana.paired(by[cfg], by[ref]) for ref in ("off", "srcfc")}
        res[cfg] = r
        f = lambda sc, ref: pct(r[sc][ref]) if sc in r else "—"  # noqa: E731
        print(f"| {label} | {f('l15_rd64', 'off')} | {f('l15_rd64', 'srcfc')} | {f('l15_rd', 'off')} | "
              f"{f('l15_rd', 'srcfc')} |")
    return res


def l15_holdout():
    cells = ana.load([os.path.join(OUT, "nfc_l15_holdout")])[0]
    res = {}
    print("\n### L1.5 留出种子（order 种子 3/4/5，mean / worst %）\n")
    print("| 场景 | dfw 对 off | dfw 对 srcfc | dfw 对 pcb |")
    print("| --- | ---: | ---: | ---: |")
    for sc in ("l15_rd", "l15_rd64"):
        by = cells.get(sc, {})
        r = {ref: ana.paired(by["dfw"], by[ref]) for ref in REFS if "dfw" in by and ref in by}
        res[sc] = r
        print(f"| {sc} | {pct(r.get('off'))} | {pct(r.get('srcfc'))} | {pct(r.get('pcb'))} |")
    return res


def main():
    cells, bad = ana.load([os.path.join(OUT, d) for d in ("nfc_base", "nfc_final", "nfc_l15")])
    # Final config = the first-version dfw with the L1.5 window lfloor 3 + lpool 36 ("Lc"). The L1.5 knobs only
    # act on same-die COC reads, so outside l15_* the first-version cells are the final config's cells.
    for sc in ("l15_rd", "l15_rd64"):
        by = cells.get(sc, {})
        by["dfw1"] = by.pop("dfw")
        by["dfw"] = by.pop("Lc")
    sweep = l15_sweep(cells)
    sweep["holdout"] = l15_holdout()
    tu = table_for(cells, FLOW_U, CFGS, REFS)
    th = table_for(cells, FLOW_H, CFGS, REFS)
    flow_md(tu, "均匀（order 种子 0/1/2）")
    flow_md(th, "hotspot f=0.5, N=6（inject 种子 1/2/3）")
    m = misses(tu) + misses(th)
    print("\n验收未过（mean > 0 或 worst > +3%）：", m or "无")
    hbm = hbm_tables()
    hs = hs_attrib()
    old = old_tables()
    ar = area()
    json.dump({"bounds": BOUNDS, "uniform": tu, "hotspot": th, "misses": m, "hbm_latency": hbm,
               "hotspot_attrib": hs, "old8_few": old, "l15_sweep": sweep, "area": ar, "bad_cells": bad},
              open(os.path.join(REPO, "docs", "srcfc_ca_model", "dfw.json"), "w"), indent=1)


if __name__ == "__main__":
    main()
