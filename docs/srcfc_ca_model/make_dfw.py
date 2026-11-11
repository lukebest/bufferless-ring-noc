#!/usr/bin/env python3
"""Result tables and dfw.json for srcfc_dfw_design.md.

Reads the cell directories of the data-flow study: references out/nfc_base, out/nfc_hbm0, out/nfc_hbm200;
v2 final out/nfc_final5 (+ _holdout, _hbm0, _hbm200, _8s, _few); rejected L2 out/nfc_final4; v1 out/nfc_final, out/nfc_l15,
out/nfc_final_8s, out/nfc_final_few, out/nfc_hs; L1.5 screens out/nfc_coc, out/nfc_coc_holdout, out/nfc_lpred,
out/nfc_l15_holdout; and the srcfc_pcb
references (out/rwc_full_8s, out/rwc_full_few, docs/srcfc_ca_model/v4.json / v5.json). Prints the markdown
tables used in the design doc and writes docs/srcfc_ca_model/dfw.json.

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
    base, _ = ana.load([os.path.join(OUT, d) for d in ("nfc_base", "nfc_final5")])
    for lat, roots in (("0", ["nfc_hbm0", "nfc_final5_hbm0"]), ("100", None),
                       ("200", ["nfc_hbm200", "nfc_final5_hbm200"])):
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
    cells = ana.load([os.path.join(OUT, d) for d in ("nfc_hbm200", "nfc_final5_hbm200")])[0]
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
    # Outside l15_* no DAT carries the COC mark, so v2 is bit-identical to v1 there (checked in v1_v2) and the
    # v1 variants in out/nfc_hs are v2's variants.
    cells = ana.load([os.path.join(OUT, d) for d in ("nfc_base", "nfc_hs", "nfc_final5")])[0]
    res = {}
    print("\n### hotspot 残差归因（inject 种子 1/2/3，对 off 的 mean / worst %）\n")
    print("| 场景 | dfw | 去掉写窗口 | wbusy 128 | wtot 768 | 前瞻 8 |")
    print("| --- | ---: | ---: | ---: | ---: | ---: |")
    for sc in ("mc_l2wr_hs", "md_hbmwr_hs", "l2_rw128_hs", "mc_rw128_hs"):
        by = cells.get(cell_key(sc), {})
        r = {c: ana.paired(by[c], by["off"]) for c in ("dfw", "ww0", "h1", "h2", "h3") if c in by}
        res[sc] = r
        print(f"| {sc} | " + " | ".join(pct(r.get(c)) for c in ("dfw", "ww0", "h1", "h2", "h3")) + " |")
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
    cells, _ = ana.load([os.path.join(OUT, d) for d in ("rwc_full_8s", "rwc_full_few", "nfc_final5_8s",
                                                        "nfc_final5_few")])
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


SRCFC_BITS = 120 * 46  # srcfc top-ring static rate: token + credit + weight, 46 bit per core


def area():
    """Area proxy, deck / out/rwc_tools/area.md rules: 1 + new state bits / 1e5, 120 cores (12 top dies),
    96 3DIO links, width = bit_length(max value), a comparator counts the width of the register it compares,
    the lookahead queue is 2 ports x entries x 7 bit HA id, threshold constants and the HA->link table are
    not counted. The AIC rows may sit in the AIC or its NI; the COC adds no state (a source code in the
    existing flit_cbusy_src of the DATs it serves).
    A read leaves the window it entered at issue, and the group mark may flip meanwhile, so each
    outstanding read keeps 1 bit (512 read tracker entries per core). Allocating the two classes from
    disjoint TxnID ranges would recover the bit from the DAT's TxnID instead (reported as alt_txnid).
    dfw does not use srcfc's top-ring static rate, so srcfc's 46 bit/core are credited when comparing with
    the srcfc hardware (net = total - 5,520)."""
    P, S, PW, WTOT, WBUSY, LWIN, LFLOOR, LPOOL, LOOK = 24, 192, 32, 384, 64, 32, 3, 36, 16
    RD_TRACK = 512                     # outstanding reads per core
    W = 8                              # largest txn, beats (512 B)
    # Maxima. A private admission tests only "below the window", so the admitted txn may overshoot it by
    # up to W-1; a borrow is tested against the pool / total, so it cannot overshoot those.
    rd_cnt = bl(P + S)                 # 3DIO read beats per link: n + w <= P, or total excess <= S
    wr_cnt = bl(WTOT)                  # write beats per link: one link can borrow all of wtot
    wsum_cnt = bl(WTOT + 7 * (PW + W - 1))  # all links: wtot reached on one link, the other 7 at PW+W-1
    lo_cnt = bl(LWIN + LPOOL)          # L1.5 beats per group: excess <= lpool once it borrows
    lpool_cnt = bl(LPOOL + 7 * (W - 1))  # L1.5 excess: lpool by borrowing + 7 groups overshooting by W-1
    wq_cnt = bl(256 * W)               # unsent write beats per core (256 writes x 8 beats)
    rows = [
        ("读：在途拍数 / 链路", rd_cnt, 8), ("读：hold 计数（装 4）", 3, 8), ("读：P / S 寄存器", bl(P) + bl(S), 1),
        ("读：在途 < P 比较", rd_cnt, 8), ("读：池计数 + 池 < S 比较", 2 * bl(S), 1), ("读：预分频 ÷48", 6, 1),
        ("写：在途拍数 / 链路", wr_cnt, 8), ("写：在途 < P_w 比较", wr_cnt, 8), ("写：P_w 寄存器", bl(PW), 1),
        ("写：全链路总在途 + wtot 寄存器 + 比较", 2 * wsum_cnt + bl(WTOT), 1),
        ("写：未发出拍数 + wbusy 寄存器 + 比较", wq_cnt + bl(WBUSY) + wq_cnt, 1),
        ("L1.5：COC 命中标记位 / 链路组", 1, 8),
        ("L1.5：每笔读进了哪个窗口（读跟踪项）", 1, RD_TRACK),
        ("L1.5：在途拍数 / 链路组", lo_cnt, 8), ("L1.5：在途 < lwin 比较", lo_cnt, 8),
        ("L1.5：lwin + lfloor 寄存器", bl(LWIN) + bl(LFLOOR), 1),
        ("L1.5：池计数 + lpool 寄存器 + 比较", 2 * lpool_cnt + bl(LPOOL), 1),
        (f"前瞻队列 2 端口 × {LOOK} 项（HA 编号）", 7, 2 * LOOK),
    ]
    core = sum(w * n for _, w, n in rows)
    dio = 96 * (12 + 9)
    coc = 0  # the COC only writes a source code into the existing flit_cbusy_src field of a DAT it serves
    total = 120 * core + dio + coc
    alt_core = core - RD_TRACK
    alt_total = 120 * alt_core + dio + coc
    v1_core = alt_core - 8             # v1 classed by target: no per-read bit, no group marks
    v1_total = 120 * v1_core + dio
    res = {"rows": [{"field": f, "bits": w, "count": n, "per_core": w * n} for f, w, n in rows],
           "per_core_bits": core, "dio_bits": dio, "coc_bits": coc, "total_bits": total,
           "proxy": 1 + total / 1e5, "srcfc_bits_credited": SRCFC_BITS,
           "net_vs_srcfc_bits": total - SRCFC_BITS, "vs_srcfc": (total - SRCFC_BITS) / 1e5,
           "pcb_proxy": 1.2938, "vs_pcb": 1 + total / 1e5 - 1.2938,
           "v1_per_core_bits": v1_core, "v1_proxy": 1 + v1_total / 1e5,
           "alt_txnid": {"per_core_bits": alt_core, "total_bits": alt_total, "proxy": 1 + alt_total / 1e5,
                         "vs_srcfc": (alt_total - SRCFC_BITS) / 1e5, "vs_pcb": 1 + alt_total / 1e5 - 1.2938}}
    print("\n### 面积代理（120 核 + 96 条 3DIO 链路）\n")
    print("| 字段 | 位宽 | 数量 | 每核 bit |")
    print("| --- | ---: | ---: | ---: |")
    for f, w, n in rows:
        print(f"| {f} | {w} | ×{n} | {w * n} |")
    print(f"| AIC（或 NI）合计 | | | {core} |")
    print(f"\n3DIO {dio:,} bit（96 × 21，与 pcb 相同）；COC 0 bit（只在已有的 flit_cbusy_src 写一个源编码）。"
          f"新增 {total:,} 位，面积代理 {res['proxy']:.4f}（相对无流控）。去掉 srcfc 的 {SRCFC_BITS:,} 位后，"
          f"相对现有 srcfc 硬件净增 {total - SRCFC_BITS:,} 位（{res['vs_srcfc']:+.4f}）；对 pcb {res['vs_pcb']:+.4f}；"
          f"对 v1（AIC 侧 L1.5 窗口，同口径 {v1_core} bit/核，{res['v1_proxy']:.4f}）{res['proxy'] - res['v1_proxy']:+.4f}。"
          f"若两类读从不相交的 TxnID 段分配、由 DAT 的 TxnID 判断退出哪个窗口（每笔 1 bit 省掉）：每核 {alt_core}，"
          f"新增 {alt_total:,} 位，代理 {res['alt_txnid']['proxy']:.4f}，对 srcfc 硬件 {res['alt_txnid']['vs_srcfc']:+.4f}，"
          f"对 pcb {res['alt_txnid']['vs_pcb']:+.4f}。")
    return res


L15_SWEEP = [("dfw1", "lwin 32, lfloor 2（第一版）"), ("f1", "lwin 32, lfloor 1"), ("f4", "lwin 32, lfloor 4"),
             ("dL4", "第一版 + 前瞻 4"), ("La", "lwin 24, lfloor 2, lpool 24"), ("Lb", "lwin 32, lfloor 2, lpool 32"),
             ("v1", "lwin 32, lfloor 3, lpool 36（v1 定稿，AIC 侧，不可实现）"), ("pOff4", "pcb 窗口放到 off 底座, 前瞻 4"),
             ("pOff16", "pcb 窗口放到 off 底座, 前瞻 16"), ("pS16", "pcb, 前瞻 16")]

COC_SWEEP = [("E0", "不区分 L1.5（v1 去掉 lwin/lfloor/lpool）"),
             ("C8", "COC 阈值 8 / 16 / 32 拍"), ("C16", "COC 阈值 16 / 32 / 64"), ("C24", "COC 阈值 24 / 48 / 96"),
             ("C32", "COC 阈值 32 / 64 / 128"), ("C48", "COC 阈值 48 / 96 / 192"), ("C64", "COC 阈值 64 / 128 / 256"),
             ("C96", "COC 阈值 96 / 192 / 384"), ("C128", "COC 阈值 128 / 256 / 512"),
             ("R2", "rfloor 2，无 COC 信号"), ("R3", "rfloor 3，无 COC 信号"),
             ("R2C8", "rfloor 2 + COC 8"), ("R2C16", "rfloor 2 + COC 16"), ("R2C20", "rfloor 2 + COC 20"),
             ("R2C24", "rfloor 2 + COC 24 / 48 / 96（第一个 v2 候选，留出种子未过）"), ("R2C32", "rfloor 2 + COC 32"),
             ("R3C8", "rfloor 3 + COC 8"), ("R3C16", "rfloor 3 + COC 16"),
             ("v1", "v1 AIC 侧 L1.5 窗口（参考，不可实现）")]


def coc_sweep(cells):
    """COC-side screen, order seeds 0-2. rfloor <= 8 does not change a 512 B read, so on l15_rd the R2Cx
    rows are the Cx cells."""
    res = {}
    print("\n### L1.5：COC 侧信号 + 读权重下限筛选（n=3，order 种子 0/1/2，mean / worst %）\n")
    print("| 配置 | l15_rd64 对 off | l15_rd64 对 srcfc | l15_rd 对 off | l15_rd 对 srcfc |")
    print("| --- | ---: | ---: | ---: | ---: |")
    for cfg, label in COC_SWEEP:
        r = {}
        for sc in ("l15_rd64", "l15_rd"):
            by = cells.get(sc, {})
            c = cfg
            if sc == "l15_rd" and c not in by:
                c = "E0" if cfg in ("R2", "R3") else "C" + cfg[3:] if cfg.startswith("R") else cfg
            if c in by:
                r[sc] = {ref: ana.paired(by[c], by[ref]) for ref in ("off", "srcfc")}
        res[cfg] = r
        f = lambda sc, ref: pct(r[sc][ref]) if sc in r else "—"  # noqa: E731
        print(f"| {label} | {f('l15_rd64', 'off')} | {f('l15_rd64', 'srcfc')} | {f('l15_rd', 'off')} | "
              f"{f('l15_rd', 'srcfc')} |")
    return res


MARK_SWEEP = [("P1", "**标记复位为 3DIO，v1 窗口（v2 定稿）**"),
              ("PLa", "标记复位为 3DIO，lwin 24, lfloor 2, lpool 24"),
              ("L2", "标记复位为 L1.5，v1 窗口（备选，128 B rw 退步）"),
              ("v1", "v1：按目标类型分类（参考，不可实现）")]


def mark_sweep():
    """COC hit mark, order seeds 0-5. References: out/nfc_base (0-2) + out/nfc_l15_holdout (3-5); v1 = the
    Lc cells (0-2) + the holdout dfw cells (3-5)."""
    cells = ana.load([os.path.join(OUT, d) for d in ("nfc_base", "nfc_l15_holdout", "nfc_lpred")])[0]
    lc = ana.load([os.path.join(OUT, "nfc_l15")])[0]
    for sc in ("l15_rd", "l15_rd64"):
        by = cells[sc]
        by["v1"] = {**lc[sc]["Lc"], **by.pop("dfw")}
    res = {}
    print("\n### L1.5：COC 命中标记（n=6，order 种子 0–5，mean / worst %）\n")
    print("| 配置 | l15_rd64 对 off | l15_rd64 对 srcfc | l15_rd 对 off | l15_rd 对 srcfc | 误分类（l15_rd64 s0） |")
    print("| --- | ---: | ---: | ---: | ---: | ---: |")
    for cfg, label in MARK_SWEEP:
        r = {sc: {ref: ana.paired(cells[sc][cfg], cells[sc][ref]) for ref in ("off", "srcfc", "pcb")}
             for sc in ("l15_rd64", "l15_rd") if cfg in cells[sc]}
        p = os.path.join(OUT, "nfc_lpred", f"l15_rd64_{cfg}_s0", "C", "summary.json")
        mis = json.load(open(p))["alw"].get("l15_mispredict") if os.path.exists(p) else None
        r["mispredict_l15_rd64_s0"] = mis
        res[cfg] = r
        f = lambda sc, ref: pct(r[sc][ref]) if sc in r else "—"  # noqa: E731
        m = f"{mis:,} / 23,040" if mis is not None else "0（按目标）"
        print(f"| {label} | {f('l15_rd64', 'off')} | {f('l15_rd64', 'srcfc')} | {f('l15_rd', 'off')} | "
              f"{f('l15_rd', 'srcfc')} | {m} |")
    hold = ana.load([os.path.join(OUT, d) for d in ("nfc_l15_holdout", "nfc_coc_holdout")])[0]
    r = {ref: ana.paired(hold["l15_rd64"]["dfw"], hold["l15_rd64"][ref]) for ref in ("off", "srcfc")}
    res["R2C24_holdout_l15_rd64"] = r
    print(f"\nCOC CBusy 候选（rfloor 2 + COC 24）在留出种子 3–5 上的 l15_rd64：对 off {pct(r['off'])}，"
          f"对 srcfc {pct(r['srcfc'])}。")
    return res


def l15_sweep(cells):
    res = {}
    print("\n### v1 参考：AIC 侧 L1.5 窗口筛选（AIC 发射时无法识别 COC 命中，不可实现；n=3，mean / worst %）\n")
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
    """Order seeds 3-5: references and v1 from out/nfc_l15_holdout, v2 from out/nfc_final5_holdout."""
    refs = ana.load([os.path.join(OUT, "nfc_l15_holdout")])[0]
    v2 = ana.load([os.path.join(OUT, "nfc_final5_holdout")])[0]
    res = {}
    print("\n### L1.5 留出种子（order 种子 3/4/5，mean / worst %）\n")
    print("| 场景 | v2 对 off | v2 对 srcfc | v2 对 pcb | v1（参考）对 off | v1 对 srcfc |")
    print("| --- | ---: | ---: | ---: | ---: | ---: |")
    for sc in ("l15_rd", "l15_rd64"):
        by = refs.get(sc, {})
        d2 = v2.get(sc, {}).get("dfw")
        r = {ref: ana.paired(d2, by[ref]) for ref in REFS if d2 and ref in by}
        r1 = {ref: ana.paired(by["dfw"], by[ref]) for ref in ("off", "srcfc") if "dfw" in by and ref in by}
        res[sc] = {"v2": r, "v1": r1}
        print(f"| {sc} | {pct(r.get('off'))} | {pct(r.get('srcfc'))} | {pct(r.get('pcb'))} | "
              f"{pct(r1.get('off'))} | {pct(r1.get('srcfc'))} |")
    fresh = ana.load([os.path.join(OUT, "nfc_final5_holdout2")])[0]
    print("\n新留出种子 6/7/8（v2 选定之后才跑，off / srcfc / pcb / v2 同批）：\n")
    print("| 场景 | v2 对 off | v2 对 srcfc | v2 对 pcb |")
    print("| --- | ---: | ---: | ---: |")
    for sc in ("l15_rd", "l15_rd64"):
        by = fresh.get(sc, {})
        r = {ref: ana.paired(by["dfw"], by[ref]) for ref in REFS if "dfw" in by and ref in by}
        res[sc]["v2_fresh_6_8"] = r
        print(f"| {sc} | {pct(r.get('off'))} | {pct(r.get('srcfc'))} | {pct(r.get('pcb'))} |")
    return res


L15 = ("l15_rd", "l15_rd64")
ID_FIELDS = ("ticks", "g_soc_time", ("mem", "rd_lat_ns"), ("mem", "wr_lat_ns"), ("mem", "rd_done"),
             ("mem", "wr_done"), ("traffic", "blocked"), "look_bypassed")


def _field(d, k):
    return d.get(k[0], {}).get(k[1]) if isinstance(k, tuple) else d.get(k)


def identity(root_a, root_b, names):
    """Cells present in both roots whose summary fields in ID_FIELDS are all equal."""
    same, diff, missing = [], [], []
    for n in names:
        pa, pb = (os.path.join(OUT, r, n, "C", "summary.json") for r in (root_a, root_b))
        if not (os.path.exists(pa) and os.path.exists(pb)):
            missing.append(n)
            continue
        a, b = json.load(open(pa)), json.load(open(pb))
        (same if all(_field(a, k) == _field(b, k) for k in ID_FIELDS) else diff).append(n)
    return {"same": len(same), "diff": diff, "missing": missing}


def v1_v2(v1, cells):
    """Outside l15_* no DAT carries the COC mark, so v2 must be bit-identical to v1 on every other cell; on the
    two L1.5 scenes v2 against v1 (v1 classified by the target, which the AIC cannot do)."""
    names = []
    for sc in FLOW_U + FLOW_H:
        if sc in L15:
            continue
        seeds = (1, 2, 3) if sc.endswith("_hs") else (0, 1, 2)
        names += [f"{cell_key(sc)}_dfw_s{s}" for s in seeds]
    ident = identity("nfc_final", "nfc_final5", names)
    olds = sorted(n for n in os.listdir(os.path.join(OUT, "nfc_final_8s")) if "_dfw_" in n)
    fews = sorted(n for n in os.listdir(os.path.join(OUT, "nfc_final_few")) if "_dfw_" in n)
    hbm = {lat: identity(f"nfc_hbm{lat}", f"nfc_final5_hbm{lat}",
                         [f"{sc}_dfw_s0" for sc in ("mc_rw", "mc_hbmrd", "mc_l2wr", "md_hbmwr")]) for lat in (0, 200)}
    res = {"identical_flow": ident, "identical_old8": identity("nfc_final_8s", "nfc_final5_8s", olds),
           "identical_few": identity("nfc_final_few", "nfc_final5_few", fews), "identical_hbm": hbm, "l15": {}}
    print("\n### v2 对 v1：L1.5 场景（mean / worst %）\n")
    print("| 场景 | v2 对 off | v1 对 off | v2 对 srcfc | v1 对 srcfc | v2 对 v1 |")
    print("| --- | ---: | ---: | ---: | ---: | ---: |")
    pp = lambda a, b: ana.paired(a, b) if a and b else None  # noqa: E731
    for sc in L15:
        by, b1 = cells.get(sc, {}), v1.get(sc, {})
        r = {"v2_off": pp(by.get("dfw"), by.get("off")), "v1_off": pp(b1.get("v1"), by.get("off")),
             "v2_srcfc": pp(by.get("dfw"), by.get("srcfc")), "v1_srcfc": pp(b1.get("v1"), by.get("srcfc")),
             "v2_v1": pp(by.get("dfw"), b1.get("v1"))}
        res["l15"][sc] = r
        print(f"| {sc} | {pct(r['v2_off'])} | {pct(r['v1_off'])} | {pct(r['v2_srcfc'])} | {pct(r['v1_srcfc'])} | "
              f"{pct(r['v2_v1'])} |")
    o, f = res["identical_old8"], res["identical_few"]
    print(f"\n逐位相同（ticks、makespan、读写时延、完成数、blocked、look_bypassed）：新用例 l15 以外 "
          f"{ident['same']}/{len(names)}（不同 {ident['diff'] or '无'}，缺 {ident['missing'] or '无'}）；旧 8 场景 "
          f"{o['same']}/{len(olds)}（缺 {o['missing'] or '无'}）；少核 {f['same']}/{len(fews)}（缺 {f['missing'] or '无'}）；"
          f"HBM 0 / 200 ns {hbm[0]['same']}/4、{hbm[200]['same']}/4。")
    return res


def l2_alt():
    """Marks reset to L1.5 (lpred=2, out/nfc_final4): every scene vs off / srcfc, n=3."""
    cells = ana.load([os.path.join(OUT, d) for d in ("nfc_base", "nfc_final4")])[0]
    res, bad = {}, []
    for sc in FLOW_U + FLOW_H:
        by = cells.get(cell_key(sc), {})
        if "dfw" not in by:
            continue
        r = {ref: ana.paired(by["dfw"], by[ref]) for ref in ("off", "srcfc")}
        res[sc] = r
        for ref, p in r.items():
            if p and (p["mean"] > 0 or p["worst"] > 3):
                bad.append((sc, ref, p))
    print("\n### 备选：标记复位为 L1.5（lpred=2，out/nfc_final4，n=3）未过的格子\n")
    print("| 场景 | 对 | mean / worst % |")
    print("| --- | --- | ---: |")
    for sc, ref, p in bad:
        print(f"| {sc} | {ref} | {pct(p)} |")
    res["misses"] = [{"scene": sc, "ref": ref, **p} for sc, ref, p in bad]
    return res


def main():
    cells, bad = ana.load([os.path.join(OUT, d) for d in ("nfc_base", "nfc_final5")])
    # v1 = first-version cells (out/nfc_final) with the lfloor 3 + lpool 36 L1.5 window ("Lc") on l15_*.
    v1 = ana.load([os.path.join(OUT, d) for d in ("nfc_final", "nfc_l15")])[0]
    for sc, by in v1.items():
        if "dfw" in by:
            by["v1"] = by.pop("Lc") if sc in ("l15_rd", "l15_rd64") else by.pop("dfw")
    screen = ana.load([os.path.join(OUT, d) for d in ("nfc_base", "nfc_coc")])[0]
    for sc in ("l15_rd", "l15_rd64"):
        screen[sc]["v1"] = v1[sc]["v1"]
    l15v1 = ana.load([os.path.join(OUT, d) for d in ("nfc_base", "nfc_final", "nfc_l15")])[0]
    for sc in ("l15_rd", "l15_rd64"):
        by = l15v1[sc]
        by["dfw1"] = by.pop("dfw")
        by["v1"] = by.pop("Lc")
    sweep = {"coc": coc_sweep(screen), "mark": mark_sweep(), "aic_v1": l15_sweep(l15v1), "holdout": l15_holdout()}
    tu = table_for(cells, FLOW_U, CFGS, REFS)
    th = table_for(cells, FLOW_H, CFGS, REFS)
    flow_md(tu, "均匀（order 种子 0/1/2）")
    flow_md(th, "hotspot f=0.5, N=6（inject 种子 1/2/3）")
    m = misses(tu) + misses(th)
    print("\n验收未过（mean > 0 或 worst > +3%）：", m or "无")
    vv = v1_v2(v1, cells)
    alt = l2_alt()
    hbm = hbm_tables()
    hs = hs_attrib()
    old = old_tables()
    ar = area()
    json.dump({"version": "v2", "bounds": BOUNDS, "uniform": tu, "hotspot": th, "misses": m, "v1_v2": vv, "l2_alt": alt,
               "hbm_latency": hbm, "hotspot_attrib": hs, "old8_few": old, "l15_sweep": sweep, "area": ar,
               "bad_cells": bad},
              open(os.path.join(REPO, "docs", "srcfc_ca_model", "dfw.json"), "w"), indent=1)


if __name__ == "__main__":
    main()
