#!/usr/bin/env python3
"""HTML report for the v4 6H8V 3D-DRAM study.

Numbers come from sweep.json, area.json, and the v4 factorial in
artifacts/3ddram_soc_sim/diag/cma_proto_v4/results.json. The thr endpoint
is the main result. cap is the storage-exact sensitivity.
"""
import base64
import io
import json
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib import font_manager
import numpy as np

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
ART = REPO / "artifacts/3ddram_soc_sim"
OUT = ART / "report" / "index.html"
FULL = 48 * 512
PROBS = (0.05, 0.10, 0.20, 0.35, 0.50, 0.75, 1.00)
CASES = (
    ("uniform", "均匀", 0),
    ("hot8", "热点 8", 0),
    ("hot24", "热点 24", 0),
    ("hot47", "热点 47", 0),
    ("hot24@19", "热点 24，vault 19", 19),
    ("hot47@46", "热点 47，vault 46", 46),
)
VAULT0 = ("uniform", "hot8", "hot24", "hot47")
ITAGS = (16, 64, 256)
ETAGS = (0, 10, 30)
CAPS = (2, 4, 8, 16)
LABEL = {
    "doc": "文档默认",
    "dist": "i-tag + e-tag",
    "hybrid": "混合预约",
    "cma": "CMA",
    "cmaspace": "CMA+space",
    "distspace": "distspace",
    "distcap": "本地帽",
}
BAR_SCHEMES = (
    ("doc", None, "文档默认", "#4c78a8"),
    ("dist", None, "i64/e10", "#f58518"),
    ("distcap", 16, "distcap N=16", "#54a24b"),
    ("cma", None, "CMA", "#e45756"),
)
FACTOR = REPO / "artifacts/3ddram_soc_sim/diag/cma_proto_v4/results.json"


def setup_font():
    for path in (
        "/usr/share/fonts/noto-cjk/NotoSansCJK-Regular.ttc",
        "/usr/share/fonts/noto-cjk/NotoSansCJK-Medium.ttc",
    ):
        if Path(path).exists():
            font_manager.fontManager.addfont(path)
            plt.rcParams["font.family"] = "sans-serif"
            plt.rcParams["font.sans-serif"] = ["Noto Sans CJK SC", "Noto Sans CJK JP", "DejaVu Sans"]
            plt.rcParams["axes.unicode_minus"] = False
            return


def fig_bytes(fig, name):
    buf = io.BytesIO()
    fig.savefig(buf, format="png", dpi=120, bbox_inches="tight", facecolor="white")
    plt.close(fig)
    data = buf.getvalue()
    path = OUT.parent / name
    path.write_bytes(data)
    return base64.b64encode(data).decode(), path, len(data)


def img(b64, alt):
    return f'<img alt="{alt}" src="data:image/png;base64,{b64}"/>'


def esc(value):
    return str(value).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def num(value, nd=1):
    if value is None:
        return "—"
    if isinstance(value, bool):
        return str(value)
    if isinstance(value, float):
        if abs(value) < 1e-9:
            value = 0.0
        return f"{value:.{nd}f}"
    return str(value)


def td(items):
    return "".join(f"<td>{esc(v)}</td>" for v in items)


def table(headers, body):
    head = "".join(f"<th>{esc(x)}</th>" for x in headers)
    rows = "".join("<tr>" + td(r) + "</tr>" for r in body)
    return f'<div class="wrap"><table><tr>{head}</tr>{rows}</table></div>'


def load_rows(path):
    if not path.exists():
        return []
    return json.loads(path.read_text())


def case_of(row):
    if row.get("mode") == "open":
        return None
    sources = row.get("sources") or 0
    if row.get("traffic") == "uniform" or not sources:
        return "uniform"
    vault = row.get("hotspot_vault") or 0
    base = f"hot{int(sources)}"
    return f"{base}@{int(vault)}" if vault else base


def finished_closed(row):
    return bool(row) and row.get("exit_code") == 0 and row.get("completed") == FULL and row.get("makespan")


def finished_open(row):
    return bool(row) and row.get("exit_code") == 0 and row.get("goodput_GBps") is not None and (row.get("completed") or 0) > 0


def rel(new, base):
    if new is None or base in (None, 0):
        return None
    return (new - base) / base * 100.0


def shorten(base, new):
    delta = rel(new, base)
    if delta is None:
        return None
    return -delta


def pct(value):
    if value is None:
        return "—"
    if abs(value) < 0.05:
        return "0.0%"
    return f"{value:+.1f}%"


def find(rows, scheme, case=None, op="read", seed=1, endpoint="thr", variant="default",
         dst_cap=None, p=None, mode=None):
    hits = []
    for row in rows:
        if row.get("scheme") != scheme or row.get("op") != op:
            continue
        if row.get("endpoint", "thr") != endpoint or row.get("variant", "default") != variant:
            continue
        if int(row.get("seed") or 1) != int(seed):
            continue
        if dst_cap is not None and row.get("dst_cap") != dst_cap:
            continue
        if dst_cap is None and scheme == "distcap" and row.get("dst_cap") not in (None, 4):
            continue
        if p is not None:
            if row.get("p") is None or abs(float(row["p"]) - float(p)) > 1e-6:
                continue
            if row.get("mode") != "open":
                continue
        elif case is not None:
            if row.get("mode") == "open" or case_of(row) != case:
                continue
        elif mode is not None and row.get("mode") != mode:
            continue
        hits.append(row)
    return hits[0] if hits else None


def family_dist(rows, case, op="read", seed=1, endpoint="thr"):
    found = []
    base = find(rows, "dist", case, op, seed, endpoint)
    if base:
        found.append(base)
    for itag in ITAGS:
        for etag in ETAGS:
            row = find(rows, f"dist_i{itag}_e{etag}", case, op, seed, endpoint)
            if row:
                found.append(row)
    return found


def best_of(rows_):
    done = [r for r in rows_ if finished_closed(r)]
    if not done:
        return None
    return min(done, key=lambda r: r["makespan"])


def best_dist(rows, case, op="read", endpoint="thr"):
    return best_of(family_dist(rows, case, op, 1, endpoint))


def best_cap(rows, case, op="read", endpoint="thr"):
    return best_of(find(rows, "distcap", case, op, 1, endpoint, dst_cap=n) for n in CAPS
                   if find(rows, "distcap", case, op, 1, endpoint, dst_cap=n))


def seed_vals(rows, scheme, case, endpoint="thr", variant="default", dst_cap=None):
    vals = []
    for seed in (1, 3, 7):
        row = find(rows, scheme, case, "read", seed, endpoint, variant, dst_cap)
        if finished_closed(row):
            vals.append(row["makespan"])
    return vals


def spread(vals):
    if len(vals) < 2 or min(vals) == 0:
        return None
    return (max(vals) - min(vals)) / min(vals) * 100.0


def ms_cell(row):
    if not finished_closed(row):
        if row and row.get("exit_code") not in (0, None):
            return f"未完成 {row.get('completed')} exit {row.get('exit_code')}"
        return "—"
    return str(int(row["makespan"]))


def resp_flits(row):
    if not row:
        return None
    hot = row.get("hot_cs")
    if not isinstance(hot, dict):
        return None
    key = "Hdat" if row.get("op") == "read" else "Hreq"
    arr = hot.get(key)
    if not isinstance(arr, list) or len(arr) < 2:
        return None
    return arr[1]


def zero_load(rows):
    lats = []
    for scheme, cap in (("doc", None), ("dist", None), ("cma", None), ("distcap", 16)):
        row = find(rows, scheme, op="read", p=0.05, dst_cap=cap)
        if finished_open(row) and row.get("avg_latency"):
            lats.append(row["avg_latency"])
    if not lats:
        row = find(rows, "dist", "uniform")
        if finished_closed(row):
            return row.get("avg_latency") or 0
    lats.sort()
    return lats[len(lats) // 2]


def tag_label(row):
    if not row:
        return "—"
    if row.get("scheme") == "dist":
        return "i64/e10"
    name = row.get("scheme") or ""
    if name.startswith("dist_i"):
        return name[len("dist_"):].replace("_e", "/e")
    if row.get("scheme") == "distcap":
        return f"N={row.get('dst_cap')}"
    return LABEL.get(row.get("scheme"), name)


def window_vals(rows, scheme, case, dst_cap=None):
    vals = []
    base = find(rows, scheme, case, dst_cap=dst_cap)
    if finished_closed(base):
        vals.append(base["makespan"])
    for window in (28, 36):
        row = find(rows, scheme, case, variant=f"w{window}", dst_cap=dst_cap)
        if finished_closed(row):
            vals.append(row["makespan"])
    return vals


def window_noise(rows, case):
    ranges = []
    for scheme, cap in (("cma", None), ("dist_i256_e0", None), ("distcap", 16)):
        width = spread(window_vals(rows, scheme, case, cap))
        if width is not None:
            ranges.append(width)
    return max(ranges) if ranges else None


def reduced_cap_pool(rows, case):
    found = []
    for scheme, cap in (("doc", None), ("dist", None), ("dist_i64_e0", None), ("distcap", 16)):
        row = find(rows, scheme, case, endpoint="cap", dst_cap=cap)
        if finished_closed(row):
            found.append(row)
    return found


def cap_pool(rows, case):
    found = []
    doc = find(rows, "doc", case, endpoint="cap")
    if finished_closed(doc):
        found.append(doc)
    for row in family_dist(rows, case, endpoint="cap"):
        if finished_closed(row):
            found.append(row)
    for n in CAPS:
        row = find(rows, "distcap", case, endpoint="cap", dst_cap=n)
        if finished_closed(row):
            found.append(row)
    return found


def cap_overview(rows):
    bits = []
    for case, label, _v in CASES:
        cma = find(rows, "cma", case, endpoint="cap")
        best = best_of(reduced_cap_pool(rows, case))
        if not (finished_closed(cma) and best):
            continue
        bits.append(f"{label} {pct(shorten(best['makespan'], cma['makespan']))}")
    if not bits:
        return ""
    return (
        "<p>存储与文档一致的 cap 端点上，相对缩减基线（doc、i64/e10、i64/e0、distcap N=16）的 CMA 缩短是："
        + "；".join(bits)
        + "。vault 0 的热点落在 +0.4% 到 +0.8%，均匀是 −1.1%。vault 19 是 +2.7%，vault 46 是 +8.7%。"
        "热点 47 和 vault 46 另用整张 dist 网格和 distcap N=4/8 核对，见 cap 一节。</p>"
    )


def overview(rows, area):
    bits = []
    beyond = []
    for case, label, _vault in CASES:
        dist = find(rows, "dist", case)
        tuned = best_dist(rows, case)
        cap = best_cap(rows, case)
        cma = find(rows, "cma", case)
        if not (finished_closed(dist) and finished_closed(cma)):
            bits.append(f"<li>{label}：没有完整的 dist/CMA 样本。</li>")
            continue
        g_dist = shorten(dist["makespan"], cma["makespan"])
        g_tuned = shorten(tuned["makespan"], cma["makespan"]) if finished_closed(tuned) else None
        g_cap = shorten(cap["makespan"], cma["makespan"]) if finished_closed(cap) else None
        noise = spread(seed_vals(rows, "cma", case))
        dist_noise = spread(seed_vals(rows, "dist", case))
        floor = max([v for v in (noise, dist_noise) if v is not None], default=None)
        mark = ""
        seed_invariant = floor is not None and floor < 0.05 and case in ("hot47", "hot47@46")
        if seed_invariant:
            wnoise = window_noise(rows, case)
            mark = "种子极差为 0.00%，种子标准不适用。"
            if wnoise is None:
                mark += "窗口 28/32/36 的扰动还没有。"
            else:
                mark += f"窗口 28/32/36 的最大极差是 {wnoise:.2f}%。"
                if case == "hot47@46" and g_cap is not None:
                    mark += f"相对最好 distcap 的 {pct(g_cap)} 未明显超过这条窗口极差，算边缘。"
                if g_tuned is not None and g_tuned > wnoise:
                    mark += "相对最好的 dist 调参仍大于这条窗口极差。"
                    beyond.append(label)
        elif floor is not None and g_tuned is not None and g_tuned > floor:
            mark = "超过种子涨落。"
            beyond.append(label)
        elif floor is not None and g_tuned is not None:
            mark = "落在种子涨落里。"
        bits.append(
            f"<li>{label}：CMA 相对 i64/e10 {pct(g_dist)}，相对最好的 dist 调参"
            f"（{tag_label(tuned)}）{pct(g_tuned)}，相对最好的 distcap（{tag_label(cap)}）{pct(g_cap)}。"
            f"CMA 种子极差 {num(noise, 2)}%，i64/e10 种子极差 {num(dist_noise, 2)}%。{mark}</li>"
        )
    area_bit = "面积文件还没有生成。"
    if area:
        ratio = area["cma"]["ge_ratio_vs_distributed"]
        tags = area["cma"]["with_itag_etag"]
        area_bit = (
            f"CMA 加 i-tag/e-tag 的 GE 是 dist 的 {ratio:.2f} 倍，"
            f"占报文存储 {tags['fraction_of_storage']*100:.2f}%。"
        )
    return (
        "<p>主结果用 thr 端点，只在读上算收益。写是读的事件级镜像：一笔事务是 1 个 REQ flit 加 1 个 DATA flit，"
        "两个平面对称，所以同一流量下写的 makespan 应当和读相同。下面的对照先核对这件事。</p>"
        "<ul>" + "".join(bits) + "</ul>"
        + ("<p>相对最好 dist 调参、并且超过所用噪声标准的点：" + "、".join(beyond) + "。</p>" if beyond else
           "<p>没有一个点在最好的 dist 调参之上还超过所用噪声标准。</p>")
        + cap_overview(rows)
        + f"<p>{area_bit}</p>"
        + space_overview(rows, area)
    )


def write_mirror(rows):
    body = []
    gaps = []
    for scheme, cap, label in (
        ("doc", None, "文档默认"), ("dist", None, "dist"),
        ("distcap", 16, "distcap N=16"), ("cma", None, "CMA"),
    ):
        for case in VAULT0:
            a = find(rows, scheme, case, "read", dst_cap=cap)
            b = find(rows, scheme, case, "write", dst_cap=cap)
            same = None
            if finished_closed(a) and finished_closed(b):
                same = a["makespan"] == b["makespan"]
                gaps.append(0.0 if same else abs(rel(b["makespan"], a["makespan"])))
            body.append([
                label, case, ms_cell(a), ms_cell(b),
                "相同" if same else ("不同" if same is False else "—"),
            ])
    ol_gaps = []
    for scheme, cap in (("doc", None), ("dist", None), ("distcap", 16), ("cma", None)):
        for p in PROBS:
            a = find(rows, scheme, op="read", p=p, dst_cap=cap)
            b = find(rows, scheme, op="write", p=p, dst_cap=cap)
            if finished_open(a) and finished_open(b) and a["goodput_GBps"]:
                ol_gaps.append(abs(rel(b["goodput_GBps"], a["goodput_GBps"])))
    if gaps and max(gaps) == 0:
        claim = "闭环读和写的 makespan 在全部对照样本上逐点相同。"
    elif gaps:
        claim = f"闭环读和写并不逐点相同，相对差最大 {max(gaps):.2f}%。"
    else:
        claim = "还没有成对的读写样本。"
    ol_claim = ""
    if ol_gaps:
        ol_claim = f"开环 goodput 的读写相对差最大 {max(ol_gaps):.3f}%。"
    return (
        f"<p>{claim}{ol_claim}这个模型里读是 REQ 到 vault、DATA 原路返回，写是 DATA 到 vault、REQ 回一个 ack。"
        "两边都是一个数据 flit 加一个控制 flit，平面对调，路径相同，所以收益只报读。</p>"
        + table(["方案", "流量", "读 makespan", "写 makespan", "是否相同"], body)
    )


def closed_table(rows):
    headers = ["流量", "文档", "i64/e10", "最好的 dist", "distcap 2", "4", "8", "16", "CMA", "扁平", "最好基线", "CMA 相对最好基线"]
    body = []
    for case, label, _v in CASES:
        cells = [label, ms_cell(find(rows, "doc", case)), ms_cell(find(rows, "dist", case))]
        tuned = best_dist(rows, case)
        cells.append(f"{ms_cell(tuned)} ({tag_label(tuned)})" if tuned else "—")
        baselines = []
        if finished_closed(find(rows, "doc", case)):
            baselines.append(find(rows, "doc", case))
        if finished_closed(tuned):
            baselines.append(tuned)
        for n in CAPS:
            row = find(rows, "distcap", case, dst_cap=n)
            cells.append(ms_cell(row))
            if finished_closed(row):
                baselines.append(row)
        cma = find(rows, "cma", case)
        flat = find(rows, "cma", case, variant="flat")
        cells.append(ms_cell(cma))
        cells.append(ms_cell(flat))
        best = best_of(baselines)
        cells.append(tag_label(best) + " " + ms_cell(best) if best else "—")
        gain = shorten(best["makespan"], cma["makespan"]) if finished_closed(best) and finished_closed(cma) else None
        cells.append(pct(gain))
        body.append(cells)
    hybrid_body = []
    for op in ("read", "write"):
        for case in VAULT0:
            row = find(rows, "hybrid", case, op)
            hybrid_body.append([op, case, row.get("exit_code") if row else "—", row.get("completed") if row else "—", ms_cell(row)])
    return (
        "<p>缩短为正表示 CMA 的 makespan 更短。最好基线是文档默认、最好的 dist 调参、四个 distcap 里最短的那个。"
        "扁平是 <code>--cma-flat 1</code>，先把 48 个源收成一个宏。</p>"
        + table(headers, body)
        + "<h3>混合预约</h3><p>混合预约在 thr 上能跑完，但 makespan 比 dist 长好几倍，只留作历史基线。低复杂度的比较对象是 dist。</p>"
        + table(["操作", "流量", "exit", "完成", "makespan"], hybrid_body)
    )


def central(rows, area):
    body = []
    for case, label, _v in CASES:
        if "@" in case:
            continue
        cells = [label]
        best_n, best_ms = None, None
        for n in CAPS:
            row = find(rows, "distcap", case, dst_cap=n)
            cells.append(ms_cell(row))
            if finished_closed(row) and (best_ms is None or row["makespan"] < best_ms):
                best_n, best_ms = n, row["makespan"]
        cells.append(f"N={best_n}" if best_n is not None else "—")
        cma = find(rows, "cma", case)
        cells.append(ms_cell(cma))
        body.append(cells)
    flat_bits = []
    for case, label, _v in CASES:
        a = find(rows, "cma", case)
        b = find(rows, "cma", case, variant="flat")
        if finished_closed(a) and finished_closed(b):
            flat_bits.append((label, rel(b["makespan"], a["makespan"])))
    deltas = [v for _, v in flat_bits if v is not None]
    span = ""
    if deltas:
        span = f"{min(deltas):+.1f}% 到 {max(deltas):+.1f}%"
    detail = "，".join(f"{label} {pct(v)}" for label, v in flat_bits)
    kbit = None
    if area and area.get("cma_flat"):
        dropped = area["cma_flat"].get("dropped_bits") or {}
        kbit = sum(dropped.values()) / 1000.0
    cost = f"{kbit:.1f} kbit" if kbit is not None else "见面积一节"
    return (
        "<p>静态本地帽要按扇入换 N。下表每个流量最短的 N 并不相同，所以一个固定帽盖不住所有热点。"
        "CMA 只维护每个 sink 一个信用池，扇入变了也不换参数。</p>"
        + table(["流量", "N=2", "N=4", "N=8", "N=16", "最短的 N", "CMA"], body)
        + "<p>宏层是为了满足宏到节点这一层的要求而留下的，存储大约是 "
        + cost
        + "。相对扁平消融，makespan 的变化（正数表示扁平更长）是 "
        + span
        + "：" + detail + "。"
        "扇出从 48 收到 14 是结构上的理由，仿真器并没有建这个模型，它仍把授权直接发到每个节点。</p>"
    )


def dist_grid(rows):
    body = []
    winners = []
    for case, label, _v in CASES:
        cells = [label]
        best = None
        for itag in ITAGS:
            for etag in ETAGS:
                scheme = "dist" if (itag, etag) == (64, 10) else f"dist_i{itag}_e{etag}"
                row = find(rows, scheme, case)
                cells.append(ms_cell(row))
                if finished_closed(row) and (best is None or row["makespan"] < best["makespan"]):
                    best = row
        winners.append(f"{label} {tag_label(best)} {ms_cell(best)}" if best else f"{label} —")
        body.append(cells)
    headers = ["流量"] + [f"i{i}/e{e}" for i in ITAGS for e in ETAGS]
    return (
        "<p>i-tag 阈值和 e-tag 预留只扫了这一格。每个流量最好的一格：" + "；".join(winners) + "。</p>"
        + table(headers, body)
    )


def seeds_table(rows):
    body = []
    for case, label, _v in CASES:
        for seed in (1, 3, 7):
            cells = [label, seed]
            baselines = []
            for scheme, cap, variant, title in (
                ("doc", None, "default", "doc"),
                ("dist", None, "default", "dist"),
                ("dist_i64_e0", None, "default", "i64/e0"),
                ("distcap", 16, "default", "cap16"),
                ("cma", None, "default", "CMA"),
                ("cma", None, "flat", "扁平"),
            ):
                row = find(rows, scheme, case, seed=seed, variant=variant, dst_cap=cap)
                cells.append(ms_cell(row))
                if title not in ("CMA", "扁平") and finished_closed(row):
                    baselines.append(row)
            cma = find(rows, "cma", case, seed=seed)
            best = best_of(baselines)
            gain = shorten(best["makespan"], cma["makespan"]) if best and finished_closed(cma) else None
            cells.append(tag_label(best) if best else "—")
            cells.append(pct(gain))
            body.append(cells)
    return (
        "<p>种子 3 和 7 的基线只有 doc、i64/e10、i64/e0 和 distcap N=16，没有整张 dist 调参表。</p>"
        + table(
            ["流量", "种子", "doc", "i64/e10", "i64/e0", "distcap16", "CMA", "扁平", "该种子最好基线", "CMA 收益"],
            body,
        )
    )


def window_section(rows):
    body = []
    for case in ("hot47", "hot47@46"):
        for scheme, cap, title in (
            ("dist_i256_e0", None, "i256/e0"),
            ("distcap", 16, "distcap N=16"),
            ("cma", None, "CMA"),
        ):
            cells = [case, title]
            for variant, label in (("default", "32"), ("w28", "28"), ("w36", "36")):
                row = find(rows, scheme, case, variant=variant, dst_cap=cap)
                cells.append(ms_cell(row))
            width = spread(window_vals(rows, scheme, case, cap))
            cells.append(num(width, 2) + "%" if width is not None else "—")
            body.append(cells)
    return (
        "<p>热点 47 和 vault 46 的种子极差是 0.00%，种子标准不适用。下面用在飞窗口 28、32、36 的扰动当噪声。</p>"
        + table(["流量", "方案", "窗口 32", "窗口 28", "窗口 36", "极差"], body)
    )


def holdout(rows):
    body = []
    for case, label, _v in (("hot24", "vault 0，24 源", 0), ("hot24@19", "vault 19，24 源", 19),
                            ("hot47", "vault 0，47 源", 0), ("hot47@46", "vault 46，47 源", 46)):
        for scheme, cap, title in (("doc", None, "doc"), ("dist", None, "i64/e10"), ("cma", None, "CMA"), ("distcap", 16, "distcap N=16")):
            row = find(rows, scheme, case, dst_cap=cap)
            dist = find(rows, "dist", case)
            gain = shorten(dist["makespan"], row["makespan"]) if finished_closed(dist) and finished_closed(row) else None
            body.append([label, title, ms_cell(row), pct(gain) if scheme != "dist" else "—"])
    return (
        "<p>CMA 的参数是在 vault 0（第 0 行第 0 列的角）上定的。vault 19 是第 2 行第 3 列，vault 46 是第 5 行第 6 列。</p>"
        + table(["位置", "方案", "makespan", "相对 i64/e10"], body)
    )


RATIO_LABEL = "窗口内完成/提供（均在第 2000 拍之后计）"


def ratio_cell(row):
    if not row or not row.get("offered") or row.get("measure_completed") is None:
        return "—"
    return f"{row['measure_completed'] / row['offered']:.3f}"


def offer_ratios(rows):
    body = []
    for p in PROBS:
        cells = [f"{p:.2f}"]
        for scheme, cap in (("dist", None), ("cma", None)):
            row = find(rows, scheme, op="read", p=p, dst_cap=cap)
            cells.append(ratio_cell(row))
        body.append(cells)
    return (
        f"<p>读开环的{RATIO_LABEL}：</p>"
        + table(["p", f"i64/e10 {RATIO_LABEL}", f"CMA {RATIO_LABEL}"], body)
    )


def open_section(rows, images):
    body = []
    for op in ("read", "write"):
        for scheme, cap, title in (
            ("doc", None, "文档默认"), ("dist", None, "i64/e10"),
            ("distcap", 16, "distcap N=16"), ("cma", None, "CMA"), ("hybrid", None, "混合预约"),
        ):
            for p in PROBS:
                row = find(rows, scheme, op=op, p=p, dst_cap=cap)
                if not row:
                    continue
                body.append([
                    "读" if op == "read" else "写", title, f"{p:.2f}",
                    num(row.get("goodput_GBps"), 1),
                    num(row.get("avg_latency"), 1),
                    num(row.get("avg_latency_offer"), 1),
                    row.get("p99_latency") if row.get("p99_latency") is not None else "—",
                    row.get("p99_latency_offer") if row.get("p99_latency_offer") is not None else "—",
                    row.get("completed"),
                    row.get("turn_refuse") if row.get("turn_refuse") is not None else "—",
                    row.get("fifo_stall") if row.get("fifo_stall") is not None else "—",
                    row.get("cma_onsets") if row.get("cma_onsets") is not None else "—",
                    ratio_cell(row),
                    row.get("exit_code"),
                ])
    refuses = []
    for p in (0.75, 1.00):
        doc = find(rows, "doc", op="read", p=p)
        dist = find(rows, "dist", op="read", p=p)
        if finished_open(doc) and finished_open(dist):
            refuses.append(
                f"p={p:.2f}：doc goodput {doc['goodput_GBps']:.0f}、turn_refuse {doc.get('turn_refuse')}、"
                f"fifo_stall {doc.get('fifo_stall')}；i64/e10 goodput {dist['goodput_GBps']:.0f}、"
                f"turn_refuse {dist.get('turn_refuse')}、fifo_stall {dist.get('fifo_stall')}"
            )
    uni = find(rows, "cma", "uniform")
    uni_note = "闭环均匀的 onset 没有记下来。"
    if finished_closed(uni):
        uni_note = (
            f"闭环均匀的 onset 是 {uni.get('cma_onsets')}，CMA 没有武装。"
            "「均匀流量不会被限速」只对闭环均匀成立。开环均匀在 p≥0.5 时 onset 已经起来了，见上表。"
        )
    return (
        "<p>每个核每拍以概率 p 产生一个均匀目的事务，源端同时只留一个 pending。测量窗是第 2000 拍之后到第 10000 拍。"
        "网络延迟从请求进入网络算起。offer 延迟只覆盖被接受的请求：Bernoulli 抽到了但 pending 槽已满的注入记入提供次数并丢掉，不进延迟。"
        f"下表的{RATIO_LABEL}是测量窗内完成数除以提供数。</p>"
        + img(images["ol_read_gp"], "read goodput")
        + img(images["ol_write_gp"], "write goodput")
        + img(images["ol_read_lat"], "read network latency")
        + img(images["ol_write_lat"], "write network latency")
        + img(images["ol_read_offer"], "read offer latency")
        + img(images["ol_write_offer"], "write offer latency")
        + "<p>文档默认（i-tag 关、e-tag 0）和 i64/e10 在 p=0.75 和 p=1.0 一起掉下去："
        + "；".join(refuses)
        + "。掉落来自 InnerSwitch 的转向拒绝，加上弹射被拒之后还在环上转的 flit，没有 e-tag 也会发生。"
        "CMA 把 goodput 留住，是因为它在源端停止向热 sink 超额注入。</p><p>"
        + uni_note + "</p>" + offer_ratios(rows)
        + table(
            ["操作", "方案", "p", "goodput GB/s", "网络延迟", "offer 延迟", "p99", "p99 offer", "完成", "turn refuse", "fifo stall", "onset", RATIO_LABEL, "exit"],
            body,
        )
    )


def bound_section(rows):
    offset = zero_load(rows)
    offset_i = int(round(offset or 0))
    sample = find(rows, "cma", "hot47") or find(rows, "dist", "hot47")
    fl47 = resp_flits(sample)
    measured = f"热点 47 的读样本上 H0 响应注入是 {fl47}。" if fl47 is not None else "热点 47 没有 hot_cs。"
    if fl47 == 42 * 512:
        measured += "这等于 42×512：47 个请求者里 5 个与 vault 同列，其余 42 个的响应注入 H0。"
    intro = (
        "<p>AIC 0 在 H0 和 V0 的折角。XY 从 vault 0 把响应先送上 H0 行环，只有目的核和 vault 同列时才直接走 V0。"
        "hot_cs 的四元组是 [弹射到 NI, 注入到环, 绕回, 注入失败]。响应离开 vault 进入 H0 的是第二项。"
        + measured
        + f"下界取这个注入数加上零负载往返 {offset_i} 拍。零负载往返是开环 p=0.05 读的网络延迟中位数，不是写死的常数。"
        "差距为负表示 makespan 比这条近似下界还短。</p>"
    )
    body = []
    for case, label, _v in CASES:
        if case == "uniform" or "@" in case:
            continue
        for scheme, cap, title in (("dist", None, "dist"), ("cma", None, "CMA")):
            row = find(rows, scheme, case, dst_cap=cap)
            fl = resp_flits(row)
            bound = fl + offset_i if fl is not None else None
            gap = row["makespan"] - bound if finished_closed(row) and bound is not None else None
            body.append([
                label, title, fl if fl is not None else "—",
                bound if bound is not None else "—", ms_cell(row),
                gap if gap is not None else "—",
            ])
    return intro + table(["流量", "方案", "H0 响应注入", "下界", "makespan", "差距"], body)


def sensitivity(rows):
    variants = (
        ("default", "默认", None),
        ("credits192", "C0=192", None),
        ("credits768", "C0=768", None),
        ("aimdhi2", "Rhi=2", None),
        ("onset2", "Non=2", None),
        ("k4", "K=4", None),
        ("flat", "扁平", None),
        ("e8l4", "E=8 L=4", None),
        ("e32l16", "E=32 L=16", None),
    )
    header = ["变体", "有效 Sat/Rhi/Rlo", "均匀", "热点 8", "热点 24", "热点 47", "p=0.50", "p=0.75", "p=1.00"]
    body = []
    for variant, title, _ in variants:
        sample = None
        for case in VAULT0:
            sample = find(rows, "cma", case, variant=variant)
            if sample and sample.get("cma_epoch") is not None:
                break
        eff = "—"
        if sample:
            eff = f"{sample.get('cma_refuse_eff')}/{sample.get('cma_aimd_hi_eff')}/{sample.get('cma_aimd_lo_eff')}"
        cells = [title, eff]
        for case in VAULT0:
            cells.append(ms_cell(find(rows, "cma", case, variant=variant)))
        for p in (0.50, 0.75, 1.00):
            row = find(rows, "cma", op="read", p=p, variant=variant)
            cells.append(num(row.get("goodput_GBps"), 1) if finished_open(row) else "—")
        body.append(cells)
    hot8 = []
    base = find(rows, "cma", "hot8")
    for variant, title, _ in variants:
        if variant == "default":
            continue
        row = find(rows, "cma", "hot8", variant=variant)
        if finished_closed(base) and finished_closed(row):
            hot8.append(f"{title} {pct(rel(row['makespan'], base['makespan']))}")
    e8 = [find(rows, "cma", case, variant="e8l4") for case in VAULT0]
    e8_note = ""
    if e8 and all(row and row.get("cma_onsets") == 0 and finished_closed(row) for row in e8):
        e8_note = "<p>周期为 8 拍、控制延迟为 4 拍时，vault 0 的均匀、热点 8、热点 24、热点 47 四个读点都没有触发热点。阈值已经按周期长度折算，短周期里仍然凑不满触发窗口。</p>"
    elif any(finished_closed(row) for row in e8):
        onsets = "，".join(f"{case} 触发 {row.get('cma_onsets')} 次" for case, row in zip(VAULT0, e8) if row)
        e8_note = f"<p>周期为 8 拍、控制延迟为 4 拍时的触发次数：{onsets}。阈值按每 16 拍的命令行取值乘上周期长度再除以 16。</p>"
    return (
        "<p>CLI 的拒绝次数和 AIMD 高低阈是「每 16 拍」。运行时 Sat = max(1, (refuse×E+8)/16)，"
        "Rhi = (aimd-hi×E+8)/16，Rlo = (aimd-lo×E)/16。所以 E=8 和 E=32 用的是归一化之后的阈值，不是把 16 拍的计数原样套到更长或更短的 epoch 上。</p>"
        + table(header, body)
        + "<p>热点 8 对旋钮不稳。相对默认 CMA 的 makespan 变化（正数表示变长）：" + "，".join(hot8) + "。</p>"
        + e8_note
    )


def endpoint_section(area):
    mapping = [
        ["每 tap 发送 FIFO，不借用", "shareBufferEn / doubleSplitEn", "false / true", "false / true"],
        ["split + 1 深 head", "splitBufferDepth", "5 + head 1 = 6", "3 + head 1 = 4"],
        ["信用返回", "crdReadyTime", "0", "0"],
        ["两向同时注入", "maxSplitNum", "2", "2"],
        ["每 NI 弹出缓冲", "outputBufferDepth", "4", "3"],
        ["NI 到设备", "ni2DeviceBufSize", "1", "1"],
        ["CHIPort 接收", "kRecvFifo", "2", "2"],
        ["接收路径合计", "2×(out+ni2device)+kRecvFifo", "12", "10"],
        ["SRAM staging", "kStaging", "10", "10"],
        ["接收到 SRAM", "kPullPerCycle", "2", "2"],
        ["链路宽度", "endpointRecv/SendPerCycle", "4/4", "4/4"],
    ]
    skid = ""
    if area and area.get("endpoint_skid"):
        sk = area["endpoint_skid"]
        skid = (
            f"<p>thr 比文档多 {sk['entries_per_plane']} 个表项每平面，DATA+REQ 共 {sk['entries']} 个，"
            f"占分母 {sk['fraction_of_storage']*100:.2f}%。cap 的增量是 {sk['cap_entries']}。"
            "多出来的是每个 tap 2 个发送槽，加上共享接收路径 2 个槽。"
            "设备到 tap 要走 bridge/CHIPort 的信用环，信用是各 tap 的最小值，最短 2 到 3 拍，4 深的 tap 盖不住这段空档。"
            "弹出侧 updateMerge 在空闲槽不多于 2 时拒绝弹射，所以 1 深的 output 既限速，又会在 maxSplitNum=2 时把环堵死。"
            "这 960 个槽是所有方案共有的，不进方案之间的面积比。</p>"
        )
    factor = ""
    if FACTOR.exists():
        blob = json.loads(FACTOR.read_text()).get("results", {})
        body = []
        for key in (
            "f_Sdoc_E10", "f_Sdoc_E22", "f_Sdoc_crd0_E10", "f_Sdoc_crd0_E22", "f_Sdoc_ms2_E22",
            "f_Ssh8_E10", "f_Ssh8_E22", "f_Ssp7_E22",
            "g_D_a", "g_D_b2", "g_D_b4", "g_D_c2", "g_D_d4", "g_D_e6",
        ):
            block = blob.get(key) or {}
            cells = [key]
            for case in ("read_uni", "read_hot24", "read_hot47"):
                row = block.get(case) or {}
                cells.append(row.get("makespan") if row.get("completed") == FULL else (row.get("makespan") or "—"))
            body.append(cells)
        factor = (
            "<p>下面是诊断时的因子扫描，数字来自 <code>cma_proto_v4/results.json</code>，不是这次 sweep。"
            "f_ 改发送深度、信用延迟和 maxSplit；g_D_ 改弹出缓冲。g_D_e 是 1 深 output，会把吞吐打穿。</p>"
            + table(["配置", "均匀", "热点 24", "热点 47"], body)
        )
    return (
        table(["文档里的东西", "库的旋钮", "thr", "cap"], mapping)
        + skid + factor
    )


def cap_focus_grid(rows):
    headers = ["流量"] + [f"i{i}/e{e}" for i in ITAGS for e in ETAGS] + ["N=4", "N=8", "N=16", "CMA"]
    body = []
    for case in ("hot47", "hot47@46"):
        cells = [case]
        for itag in ITAGS:
            for etag in ETAGS:
                scheme = "dist" if (itag, etag) == (64, 10) else f"dist_i{itag}_e{etag}"
                cells.append(ms_cell(find(rows, scheme, case, endpoint="cap")))
        for n in (4, 8, 16):
            cells.append(ms_cell(find(rows, "distcap", case, endpoint="cap", dst_cap=n)))
        cells.append(ms_cell(find(rows, "cma", case, endpoint="cap")))
        body.append(cells)
    return "<h3>热点 47 的完整基线</h3>" + table(headers, body)


def cap_section(rows):
    body = []
    for case, label, _v in CASES:
        dist = find(rows, "dist", case, endpoint="cap")
        cma = find(rows, "cma", case, endpoint="cap")
        doc = find(rows, "doc", case, endpoint="cap")
        e0 = find(rows, "dist_i64_e0", case, endpoint="cap")
        cap16 = find(rows, "distcap", case, endpoint="cap", dst_cap=16)
        gain = shorten(dist["makespan"], cma["makespan"]) if finished_closed(dist) and finished_closed(cma) else None
        best = best_of(cap_pool(rows, case))
        gain_b = shorten(best["makespan"], cma["makespan"]) if best and finished_closed(cma) else None
        who = tag_label(best) if best else "—"
        body.append([
            label, ms_cell(doc), ms_cell(dist), ms_cell(e0), ms_cell(cap16), ms_cell(cma),
            pct(gain), f"{who} {pct(gain_b)}",
        ])
    ol_body = []
    for p in (0.50, 1.00):
        for scheme, cap, title in (("doc", None, "doc"), ("dist", None, "i64/e10"), ("dist_i64_e0", None, "i64/e0"),
                                   ("distcap", 16, "distcap N=16"), ("cma", None, "CMA")):
            row = find(rows, scheme, op="read", p=p, endpoint="cap", dst_cap=cap)
            ol_body.append([f"{p:.2f}", title, num(row.get("goodput_GBps"), 1) if finished_open(row) else "—",
                            num(row.get("avg_latency"), 1) if row else "—"])
    return (
        "<p>cap 把发送收成文档的 4（split 3 + head 1），接收路径收成 10。热节点的 tap 出口在这个深度上先顶满。"
        "缩减基线是 doc、i64/e10、i64/e0 和 distcap N=16。热点 47 和 vault 46 再把 9 格 dist 和 distcap N=4/8 加进来，"
        "表里的「最好基线」用该行实际有的全部基线。开环 p=1 的 goodput 仍然明显高于 i64/e10。</p>"
        + table(["流量", "doc", "i64/e10", "i64/e0", "distcap16", "CMA", "相对 i64/e10", "最好基线"], body)
        + cap_focus_grid(rows)
        + table(["p", "方案", "goodput GB/s", "网络延迟"], ol_body)
    )


def history(rows):
    v1_path = ART / "sweep_v1_buggy.json"
    v3_path = ART / "sweep_v3_share8.json"
    v1 = {r["name"]: r for r in load_rows(v1_path)}
    v3 = {r["name"]: r for r in load_rows(v3_path)}
    v1_row = v1.get("ol_dist_read_p1.00") or {}
    v3_row = v3.get("ol_dist_read_p1.00") or {}
    v3_bits = []
    for case in ("hot8", "hot24", "hot47"):
        a = v3.get(f"cl_dist_read_{case}")
        b = v3.get(f"cl_cma_read_{case}")
        if a and b and a.get("makespan") and b.get("makespan"):
            v3_bits.append(f"{case} {shorten(a['makespan'], b['makespan']):+.1f}%")
    v3_text = "，".join(v3_bits) if v3_bits else "这次归档里没有成对的热点样本"
    return (
        "<ul>"
        "<li><b>v1。</b><code>dualRingRRFlag</code> 把同一对源宿的 XY 和 YX 混在一起，环上形成路由死锁。"
        "响应的接收信用和请求 staging 耦在一起，请求者、vault、响应互相等，协议死锁。"
        "vault 上限 32 项，流水 40 拍再加送出响应的 1 拍，持续速率是 32/41 = 0.78 txn/周期。"
        "高负载的完成数和热点结论都不能用。"
        f"v1 的 i64/e10 开环 p=1.0 完成 {v1_row.get('completed', '—')}，"
        f"同一配置在 share-8 的 v3 里完成 {v3_row.get('completed', '—')}。"
        "少的那一边是进度停住，交换 FIFO 是满的。</li>"
        "<li><b>v2。</b>改成确定的 XY，响应通道分开，vault 改成理想流水。热点下界落到库端点每通道每拍 1 个 flit。v2 未归档完整扫描。</li>"
        f"<li><b>v3。</b>端点改成每拍 4 个 flit，发送仍是 share-8，弹出路径合计 22。吞吐对了，存储不是文档的深度。"
        f"CMA 相对 dist 的 makespan 缩短是 {v3_text}。正数表示 CMA 更短。</li>"
        "<li><b>v3.1。</b>按文档把深度逐项对齐（split 3、output 1、接收合计 10，并且 maxSplitNum=1）。"
        "1 深的 output 被 updateMerge 拒绝，吞吐大约减半，CMA 在热点上比 dist 更长。maxSplitNum=2 配这只 1 深 output 会直接把环堵死。</li>"
        "<li><b>v4。</b>因子扫描把这三处库的流水线行为拆开。主结果用 thr：文档的每拍吞吐，外加写明的 skid。"
        "cap 是存储与文档一致的灵敏度。dist 的 i-tag/e-tag 和 distcap 的 N 都扫过。CMA 改成 C=384、aimd-hi=8。</li>"
        "</ul>"
    )


def area_section(area):
    if not area:
        return "<p>没有 area.json。</p>"
    rows = []
    for key, label in (
        ("doc", "文档默认"),
        ("distributed", "i-tag + e-tag"),
        ("hybrid", "混合预约"),
        ("cma", "CMA 自身"),
        ("cma_flat", "扁平 CMA（无宏控制器）"),
        ("distcap", "distcap + 标签"),
    ):
        item = area[key]
        rows.append([
            label, item["bits"],
            num(item["fraction_of_storage"] * 100, 3) + "%",
            num(item["ge"], 0),
            num(item["mm2"], 4),
        ])
    tags = area["cma"]["with_itag_etag"]
    rows.append([
        "CMA + i-tag/e-tag", tags["bits"],
        num(tags["fraction_of_storage"] * 100, 3) + "%",
        num(tags["ge"], 0),
        num(tags["mm2"], 4),
    ])
    if area.get("cmaspace"):
        cs = area["cmaspace"]
        rows.append([
            "CMA+space（CMA + 标签 + 空间）", cs["bits"],
            num(cs["fraction_of_storage"] * 100, 3) + "%",
            num(cs["ge"], 0),
            num(cs["mm2"], 4),
        ])
        dlt = cs["delta_vs_cma_with_tags"]
        rows.append([
            "其中相对 CMA+标签 的增量", dlt["bits"],
            num(dlt["fraction_of_storage"] * 100, 3) + "%",
            num(dlt["ge"], 0),
            num(dlt["mm2"], 4),
        ])
    sk = area["endpoint_skid"]
    rows.append([
        "thr skid（不进方案比）", sk["bits"],
        num(sk["fraction_of_storage"] * 100, 2) + "%",
        num(sk["ge"], 0),
        num(sk["mm2"], 4),
    ])
    comp = area["cma"]["components_bits"]
    comp_rows = [[name, bits] for name, bits in comp.items()]
    fsm = area["cma"]["maxmin_fsm"]
    text = (
        f"<p>分母是文档第 9 节 DATA+REQ 的 {area['assumptions']['packet_entries']} 个表项 × "
        f"{area['assumptions']['packet_bits']} bit，标签在两个平面上都计。"
        f"CMA 加标签的 GE 是 dist 的 {area['cma']['ge_ratio_vs_distributed']:.2f} 倍。"
        f"一个 CMA 实例服务当前操作的请求平面，检测器输入按两个平面计。"
        f"Max-min 是 {fsm['parallel_compare_subtract_units']} 路并行比较/减法，加一个 "
        f"{fsm['divider_bits']} 位除法，共 {fsm['ge']} GE。"
        f"侧带每节点上行 {area['cma']['sideband_up_per_node']} 根、下行 {area['cma']['sideband_down_per_node']} 根。"
        f"distcap 是 {area['distcap']['counters']} 个 {area['distcap']['counter_width_bits']} 位计数器。</p>"
        f"<p>{esc(area['assumptions']['endpoint_not_charged'])}</p>"
    )
    return table(["方案", "附加 bit", "占报文存储", "GE", "mm²"], rows) + table(["CMA 存储", "bit"], comp_rows) + text


def limitations(rows, offset):
    cma = find(rows, "cma", "hot8")
    fl = resp_flits(cma)
    hot8 = ""
    if finished_closed(cma) and fl is not None and offset:
        bound = fl + int(round(offset))
        hot8 = f"<p>热点 8 贴着单 lane 下界：H0 响应 {fl}，下界 {bound}，CMA makespan {cma['makespan']}，差距 {cma['makespan'] - bound}。已经排在 lane 上的 flit 削不掉。</p>"
    return (
        hot8
        + "<p>参数是在 vault 0 的流量上定的。vault 19 和 vault 46 的表是没再调过的结果。</p>"
        "<p>i-tag 和 e-tag 只扫了 16/64/256 和 0/10/30 这一格。</p>"
        "<p>打开 sanitizer 时 esl_wrapper 的 S3、S4、S5_off 会撞上 <code>TCsHighWay.cpp</code> 第 666 和 535 行已有的未定义行为。"
        "同一失败在打补丁之前的树上就有。黄金结果用 <code>--no-sanitize</code>。</p>"
        "<p>vault 是 harness 的假设。交接文档里没有 DRAM。</p>"
        "<p>后来补的 32 次运行（窗口扰动和 cap 端点的 dist 网格）用的是只加了控制延迟为 0 时抛错的新二进制。"
        "同一条 thr 闭环 CMA 热点 47，新旧二进制写出的 summary.json 逐字节相同。</p>"
    )


def failure_section(rows):
    bad = [r for r in rows if r.get("exit_code") not in (0, None)]
    bad.sort(key=lambda r: r["name"])
    if not bad:
        return "<p>矩阵里没有非 0 退出。</p>"
    body = []
    for r in bad:
        if r.get("timed_out"):
            reason = "超时"
        elif r.get("exit_code") == 3:
            reason = "周期上限内没完成"
        elif r.get("exit_code") == 5 or r.get("frozen") is True:
            reason = "停滞（看门狗）"
        else:
            reason = "模拟器退出"
        body.append([r["name"], r.get("scheme"), r.get("exit_code"), r.get("completed"), num(r.get("elapsed_s"), 1), reason])
    return table(["运行", "方案", "exit", "完成", "耗时 s", "原因"], body)


def conclusion(rows, area):
    gains = []
    for case, label, _v in CASES:
        cma = find(rows, "cma", case)
        tuned = best_dist(rows, case)
        dist = find(rows, "dist", case)
        if finished_closed(cma) and finished_closed(tuned):
            gains.append((label, shorten(tuned["makespan"], cma["makespan"]), shorten(dist["makespan"], cma["makespan"]) if finished_closed(dist) else None))
    text = "；".join(f"{label} 相对最好 dist {pct(g)}（相对默认 dist {pct(gd)}）" for label, g, gd in gains)
    ratio = area["cma"]["ge_ratio_vs_distributed"] if area else None
    frac = area["cma"]["with_itag_etag"]["fraction_of_storage"] * 100 if area else None
    area_s = f"CMA 加标签的 GE 是 dist 的 {ratio:.2f} 倍，占报文存储 {frac:.2f}%。" if ratio else ""
    ol = ""
    d75 = find(rows, "dist", op="read", p=0.75)
    c75 = find(rows, "cma", op="read", p=0.75)
    d10 = find(rows, "dist", op="read", p=1.00)
    c10 = find(rows, "cma", op="read", p=1.00)
    if finished_open(d75) and finished_open(c75) and finished_open(d10) and finished_open(c10):
        g75 = rel(c75["goodput_GBps"], d75["goodput_GBps"])
        g10 = rel(c10["goodput_GBps"], d10["goodput_GBps"])
        ol = f"开环读 p=0.75 的 goodput 比 dist 高 {g75:.0f}%，p=1.00 高 {g10:.0f}%。"
    return (
        f"<p>thr 上，CMA 相对最好的 dist 调参：{text}。"
        "均匀接近持平。热点 8 轻，相对最好的 dist 略差，而且这个差落在种子涨落里。"
        f"{ol}热点 47 和 vault 46 的种子极差是 0.00%，种子标准不适用。"
        f"窗口 28/32/36 的最大极差：热点 47 是 {num(window_noise(rows, 'hot47'), 2)}%，"
        f"vault 46 是 {num(window_noise(rows, 'hot47@46'), 2)}%。"
        f"vault 46 相对 distcap 的收益和这条窗口噪声比，算边缘。{area_s}"
        f"{space_conclusion(rows, area)}</p>"
    )


def curve(rows, op, field):
    fig, ax = plt.subplots(figsize=(7.2, 4.2))
    for scheme, cap, title, color in BAR_SCHEMES:
        ys = []
        for p in PROBS:
            row = find(rows, scheme, op=op, p=p, dst_cap=cap)
            ys.append(row[field] if finished_open(row) else float("nan"))
        ax.plot(PROBS, ys, marker="o", color=color, label=title)
    ax.set_xticks(list(PROBS))
    ax.set_xticklabels([f"{p:.2f}" for p in PROBS], rotation=45, ha="right")
    ax.set_xlabel("注入概率 p")
    ylabel = {"goodput_GBps": "Goodput (GB/s)", "avg_latency": "网络延迟（周期）", "avg_latency_offer": "含源端等待的延迟（周期）"}[field]
    ax.set_ylabel(ylabel)
    ax.set_title(("读" if op == "read" else "写") + " " + ylabel)
    ax.set_ylim(bottom=0)
    ax.grid(True, alpha=0.3)
    ax.legend()
    fig.tight_layout()
    return fig


def makespan_bars(rows):
    labels = [label for case, label, _v in CASES if case in VAULT0]
    x = np.arange(len(labels))
    width = 0.18
    fig, ax = plt.subplots(figsize=(8.2, 4.4))
    for i, (scheme, cap, title, color) in enumerate(BAR_SCHEMES):
        vals = []
        for case in VAULT0:
            row = find(rows, scheme, case, dst_cap=cap)
            vals.append(row["makespan"] if finished_closed(row) else float("nan"))
        ax.bar(x + (i - 1.5) * width, vals, width, label=title, color=color)
    ax.set_xticks(x)
    ax.set_xticklabels(labels)
    ax.set_ylabel("makespan（周期）")
    ax.set_title("闭环读 makespan")
    ax.legend()
    ax.grid(True, axis="y", alpha=0.3)
    fig.tight_layout()
    return fig


def gain_bars(rows):
    labels, vs_dist, vs_best = [], [], []
    for case, label, _v in CASES:
        dist = find(rows, "dist", case)
        cma = find(rows, "cma", case)
        pool = []
        doc = find(rows, "doc", case)
        if finished_closed(doc):
            pool.append(doc)
        tuned = best_dist(rows, case)
        if finished_closed(tuned):
            pool.append(tuned)
        for n in CAPS:
            row = find(rows, "distcap", case, dst_cap=n)
            if finished_closed(row):
                pool.append(row)
        best = best_of(pool)
        labels.append(label)
        vs_dist.append(shorten(dist["makespan"], cma["makespan"]) if finished_closed(dist) and finished_closed(cma) else float("nan"))
        vs_best.append(shorten(best["makespan"], cma["makespan"]) if best and finished_closed(cma) else float("nan"))
    x = np.arange(len(labels))
    fig, ax = plt.subplots(figsize=(8.2, 4.2))
    ax.bar(x - 0.18, vs_dist, 0.36, color="#f58518", label="相对 i64/e10")
    ax.bar(x + 0.18, vs_best, 0.36, color="#e45756", label="相对最好基线")
    ax.axhline(0, color="#444", linewidth=0.8)
    ax.set_xticks(x)
    ax.set_xticklabels(labels, rotation=20, ha="right")
    ax.set_ylabel("CMA 缩短 %")
    ax.set_title("CMA vs dist")
    ax.legend()
    ax.grid(True, axis="y", alpha=0.3)
    fig.tight_layout()
    return fig


PSEUDO = """\
src_macro(s, d):
    same row -> H ring of that row
    same col -> V ring of that column
    else     -> H ring of s's row

each cycle, at sink d, on the request plane of this op:
    if any NI of d has m_isOutFull: refuse[d] += 1

every E cycles, at time t, each node emits a report:
    it arrives at the arbiter at t+L
    fields: credited returns, uncredited returns, expired tokens,
            backlog, refuse count, want[src][dst]

arbiter applies every report with arrive <= now, in order:
    outstanding -= credited returns + expired + uncredited returns
    push refuse into a window of Non epochs
    if the window is full and the sum >= Non * Sat and hot entries < K:
        mark d hot, cap = C0, count an onset
    if d is hot and backlog <= Toff and refuse < Sat/2 for Rel epochs:
        clear hot
    if d is hot:
        if refuse > Rhi: cap = max(Cmin, cap - cap/8)
        if refuse <= Rlo and the previous cap was exhausted:
                         cap = min(Cmax, cap + Cinc)
        max-min the free credits across source macros
        a macro's demand cap is requesters * Gmax
        inside a macro, round-robin, at most Gmax tokens per node
        ship the grant; sources apply it at decision + L
        tokens still unused when the next grant arrives are dropped

inject(src, dst):
    i-tag and e-tag still admit the node onto its macro
    if dst is not in the source hot view: send, no CMA token
    else if tok[src][dst] == 0: wait, and remember want
    else: consume one token, set the 1-bit credited header, send
responses are never gated; the sink echoes the credited bit
"""


SVG_DEFS = (
    "<defs>"
    + "".join(
        f'<marker id="{n}" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" '
        f'orient="auto-start-reverse"><path d="M0,0 L10,5 L0,10 z" fill="{c}"/></marker>'
        for n, c in (("ab", "#4c78a8"), ("ao", "#f58518"), ("ar", "#e45756"), ("ag", "#54a24b"), ("ak", "#555"))
    )
    + "</defs>"
)
ARROW_COLOR = {"ab": "#4c78a8", "ao": "#f58518", "ar": "#e45756", "ag": "#54a24b", "ak": "#555"}


def svg_text(x, y, lines, size=12, anchor="middle", fill="#222", weight="normal", halo=False):
    if isinstance(lines, str):
        lines = [lines]
    out = []
    h = ' stroke="#fff" stroke-width="3" paint-order="stroke"' if halo else ""
    for i, line in enumerate(lines):
        out.append(
            f'<text x="{x}" y="{y + i * (size + 3)}" font-size="{size}" text-anchor="{anchor}" '
            f'fill="{fill}" font-weight="{weight}"{h}>{esc(line)}</text>'
        )
    return "".join(out)


def svg_box(x, y, w, h, lines, fill="#f4f6fa", stroke="#8a97ad", size=12, title=None, dash=False):
    d = ' stroke-dasharray="5 3"' if dash else ""
    out = [f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="6" fill="{fill}" stroke="{stroke}"{d}/>']
    ty = y + 18
    if title:
        out.append(svg_text(x + w / 2, ty, title, size + 1, weight="bold"))
        ty += size + 6
    out.append(svg_text(x + w / 2, ty, lines, size))
    return "".join(out)


def svg_arrow(x1, y1, x2, y2, marker, dashed=False, width=1.8):
    d = ' stroke-dasharray="6 4"' if dashed else ""
    return (
        f'<line x1="{x1}" y1="{y1}" x2="{x2}" y2="{y2}" stroke="{ARROW_COLOR[marker]}" '
        f'stroke-width="{width}"{d} marker-end="url(#{marker})"/>'
    )


def cma_structure_svg():
    p = [f'<svg viewBox="0 0 1120 560" width="100%" xmlns="http://www.w3.org/2000/svg">{SVG_DEFS}']
    gx = lambda c: 70 + c * 58
    gy = lambda r: 90 + r * 48
    p.append(svg_text(260, 24, "6×8 AIC 网格：每行一条 H 环，每列一条 V 环，宏 = 环", 14, weight="bold"))
    # rings
    for r in range(6):
        hl = r == 3
        p.append(
            f'<line x1="40" y1="{gy(r)}" x2="{gx(7) + 30}" y2="{gy(r)}" '
            f'stroke="{"#4c78a8" if hl else "#c3c9d4"}" stroke-width="{5 if hl else 2}"/>'
        )
        p.append(svg_text(24, gy(r) + 4, f"H{r}", 11, fill="#4c78a8" if hl else "#777"))
    for c in range(8):
        p.append(f'<line x1="{gx(c)}" y1="62" x2="{gx(c)}" y2="{gy(5) + 28}" stroke="#d9dde5" stroke-width="2"/>')
        p.append(svg_text(gx(c), 58, f"V{c}", 11, fill="#777"))
    for r in range(6):
        for c in range(8):
            hot = r == 0 and c == 0
            src = r == 3 and c == 5
            fill = "#e45756" if hot else ("#4c78a8" if src else "#fff")
            p.append(f'<circle cx="{gx(c)}" cy="{gy(r)}" r="{9 if hot or src else 6}" fill="{fill}" stroke="#555"/>')
    # request path: src (3,5) -> H3 west -> turn at c0 -> V0 north -> AIC0
    sx, sy = gx(5), gy(3)
    p.append(
        f'<polyline points="{sx - 10},{sy - 6} {gx(0) + 12},{sy - 6} {gx(0) + 12},{gy(0) + 14}" fill="none" '
        f'stroke="#e45756" stroke-width="2.4" stroke-dasharray="7 4" marker-end="url(#ar)"/>'
    )
    # response path: AIC0 -> H0 east -> V5 south -> src
    p.append(
        f'<polyline points="{gx(0) + 12},{gy(0) - 12} {sx + 10},{gy(0) - 12} {sx + 10},{sy - 12}" fill="none" '
        f'stroke="#54a24b" stroke-width="2.4" marker-end="url(#ag)"/>'
    )
    p.append(svg_text(sx + 14, sy + 24, "源节点", 11, anchor="start", fill="#4c78a8", weight="bold"))
    p.append(svg_text(gx(0) - 12, gy(0) + 30, "热点 sink", 11, anchor="end", fill="#e45756", weight="bold"))
    p.append(svg_text(gx(2) + 6, sy - 14, "请求：被令牌门控", 11, fill="#e45756"))
    p.append(svg_text(gx(3) + 14, gy(0) - 18, "响应：不门控", 11, fill="#54a24b"))
    p.append(svg_text(gx(5) + 6, gy(4) + 28, "源宏 = H3（加粗蓝线）", 11, anchor="start", fill="#4c78a8"))
    p.append(
        svg_box(
            30, 392, 470, 76,
            [
                "节点进宏、宏上环、宏内转向：仍由 i-tag / e-tag 分布式调度，CMA 不改。",
                "CMA 只决定：源宏里的哪些节点此刻可以向热点 sink 发请求。",
            ],
            fill="#fff8ec", stroke="#f0b35c", size=12, title="分工", dash=True,
        )
    )
    p.append(
        svg_box(
            30, 482, 470, 62,
            ["圆点 = AIC / 宏上节点；蓝 = 源节点；红 = 热点 sink（AIC 0）。", "红虚线 = 请求 XY 路径，绿实线 = 响应路径。"],
            fill="#fff", stroke="#ccc", size=11,
        )
    )
    # right panel
    rx = 590
    p.append(
        svg_box(
            rx, 40, 400, 150,
            ["热表 K 项：sink id、信用帽 Cd、在途 out、窗口、calm", "触发：连续 Non 个 epoch 拒绝和 ≥ Non×Sat → 标热，Cd = C0", "AIMD：拒绝 > Rhi 则 Cd −= Cd/8；拒绝 ≤ Rlo 且帽用尽则 Cd += Cinc", "第一级：avail = Cd − out，对源宏做 max-min"],
            fill="#eaf1fb", stroke="#4c78a8", title="中央 CMA 仲裁器（1 个）", size=12,
        )
    )
    p.append(
        svg_box(
            rx, 250, 400, 78,
            ["第二级：宏内轮询，每节点每 epoch ≤ Gmax", "令牌用掉或作废：下一批授权到达时，没用完的清零"],
            fill="#fff3e3", stroke="#f58518", title="宏控制器（14 个：H0–H5、V0–V7）", size=12,
        )
    )
    p.append(
        svg_box(
            rx, 388, 190, 84,
            ["tok[src][dst]、want 位", "热视图 hot_view[dst]", "请求头带 1 位 credited"],
            fill="#eef6ec", stroke="#54a24b", title="节点（48 个）", size=12,
        )
    )
    p.append(
        svg_box(
            rx + 210, 388, 190, 84,
            ["每拍：任一请求平面 NI", "m_isOutFull 置位 → refuse++", "同时统计积压、credited 归还"],
            fill="#fdecec", stroke="#e45756", title="sink 本地检测器（48 个）", size=12,
        )
    )
    # sideband arrows
    p.append(
        f'<polyline points="{rx + 400},430 {rx + 424},430 {rx + 424},115 {rx + 402},115" fill="none" '
        f'stroke="#4c78a8" stroke-width="2.2" marker-end="url(#ab)"/>'
    )
    p.append(svg_text(rx + 432, 280, ["报告", "t → t+L"], 11, anchor="start", fill="#4c78a8"))
    p.append(svg_arrow(rx + 105, 388, rx + 105, 336, "ao", width=2.2))
    p.append(svg_text(rx + 20, 372, "令牌", 11, anchor="start", fill="#f58518"))
    p.append(svg_arrow(rx + 105, 250, rx + 105, 198, "ao", width=2.2))
    p.append(svg_text(rx + 113, 222, "授权 T → T+L", 11, anchor="start", fill="#f58518"))
    p.append(svg_arrow(rx + 105 + 40, 388, rx + 105 + 40, 336, "ab", dashed=True))
    p.append(svg_text(rx + 150, 372, "want 位", 11, anchor="start", fill="#4c78a8"))
    p.append(svg_text(rx + 200, 500, "报告和授权各延迟 L = 8 拍，每 E = 16 拍一轮", 12, fill="#444"))
    p.append(svg_text(rx + 200, 520, "决策只用已经送达的报告，没有零延迟的全局信息", 12, fill="#444"))
    p.append("</svg>")
    return "".join(p)


def cma_sequence_svg():
    xs = {"src": 110, "mac": 370, "arb": 630, "snk": 890}
    names = {"src": "源节点", "mac": "源宏控制器", "arb": "中央仲裁器", "snk": "热点 sink"}
    p = [f'<svg viewBox="0 0 1000 690" width="100%" xmlns="http://www.w3.org/2000/svg">{SVG_DEFS}']
    for k, x in xs.items():
        p.append(svg_box(x - 70, 10, 140, 34, [names[k]], fill="#e9edf5", stroke="#667", size=13))
        p.append(f'<line x1="{x}" y1="44" x2="{x}" y2="680" stroke="#999" stroke-width="1.2" stroke-dasharray="4 4"/>')

    def tick(y, label):
        p.append(f'<line x1="14" y1="{y}" x2="986" y2="{y}" stroke="#ddd" stroke-dasharray="2 4"/>')
        p.append(svg_text(14, y - 3, label, 11, anchor="start", fill="#888", halo=True))

    def note(k, y, h, w, lines, fill="#f9f9f9", stroke="#aaa"):
        p.append(svg_box(xs[k] - w / 2, y, w, h, lines, fill=fill, stroke=stroke, size=11))

    # phase 1
    note("src", 62, 50, 200, ["头请求目的在热视图且 tok = 0", "→ 阻塞，记 want = 1"], "#fdf3f3", "#e45756")
    note("snk", 62, 50, 200, ["每拍：NI.m_isOutFull", "置位 → refuse[d]++"], "#fdf3f3", "#e45756")
    tick(135, "epoch 边界 t（每 E = 16 拍）")
    p.append(svg_arrow(xs["snk"], 140, xs["arb"] + 6, 190, "ab"))
    p.append(svg_text(810, 180, ["报告：refuse、backlog、", "cret / uret / 过期令牌"], 11, fill="#4c78a8", halo=True))
    p.append(svg_arrow(xs["src"], 140, xs["arb"] - 6, 190, "ab"))
    p.append(svg_text(260, 175, "报告：want[src][dst]", 11, fill="#4c78a8", halo=True))
    tick(195, "t + L：仲裁器收到（L = 8 拍）")
    note(
        "arb", 205, 76, 300,
        ["① 窗口和 ≥ Non×Sat 且热表未满 → 标热，Cd = C0", "② AIMD 调帽：拒绝 > Rhi 减 1/8，≤ Rlo 加 Cinc", "③ 对源宏 max-min：avail = Cd − out"],
        "#eaf1fb", "#4c78a8",
    )
    tick(300, "决策时刻 T")
    p.append(svg_arrow(xs["arb"], 305, xs["mac"] + 6, 355, "ao"))
    p.append(svg_text(645, 322, ["授权 g[宏]", "（只发给有需求的宏）"], 11, anchor="start", fill="#f58518", halo=True))
    tick(360, "T + L：授权到达源宏")
    note("mac", 370, 50, 250, ["宏内轮询，每节点 ≤ Gmax", "未用完的令牌下批到达时作废"], "#fff3e3", "#f58518")
    p.append(svg_arrow(xs["mac"], 430, xs["src"] + 6, 460, "ao"))
    p.append(svg_text(210, 434, "令牌 tok[src][dst] = n", 11, fill="#f58518", halo=True))
    note("src", 470, 50, 200, ["tok > 0：消耗 1 个令牌", "请求头 credited = 1"], "#eef6ec", "#54a24b")
    # data path
    p.append(svg_arrow(xs["src"], 545, xs["snk"] - 6, 570, "ar"))
    p.append(svg_text(500, 543, "请求 REQ（credited = 1）：i-tag / e-tag 上环、经宏到达", 11, fill="#e45756", halo=True))
    note("snk", 585, 34, 200, ["vault 40 拍后产生响应"], "#f9f9f9", "#aaa")
    p.append(svg_arrow(xs["snk"], 635, xs["src"] + 6, 660, "ag", dashed=True))
    p.append(svg_text(500, 636, "响应 DATA / ack：回显 credited 位，不查令牌，不被门控", 11, fill="#54a24b", halo=True))
    p.append(svg_arrow(xs["snk"], 668, xs["arb"] + 6, 680, "ab", dashed=True))
    p.append(svg_text(840, 664, "下一报告：cret 归还，out[d] −= …", 11, fill="#4c78a8", anchor="end", halo=True))
    p.append("</svg>")
    return "".join(p)


def cma_diagrams():
    return (
        "<h3>结构示意图</h3>"
        '<div class="wrap">' + cma_structure_svg() + "</div>"
        "<p>左边是 6×8 网格：红虚线是一条请求从源节点走 XY 到热点 sink，绿线是响应回程。"
        "右边是控制面：sink 本地检测器把拒绝计数送给唯一的中央仲裁器，仲裁器对源宏（环）分配信用，"
        "宏控制器在宏内把信用拆成节点令牌。数据面不变，仍然是 i-tag / e-tag。</p>"
        "<h3>交互时序图</h3>"
        '<div class="wrap">' + cma_sequence_svg() + "</div>"
        "<p>一轮从 epoch 边界 t 开始：报告 t+L 到仲裁器，仲裁器在 T 决策，授权 T+L 到源端。"
        "令牌生效之前，热点的请求在源端等待；响应一直不受门控，并把 credited 位带回，仲裁器在后续报告里据此归还信用。</p>"
    )


def cma_design(rows):
    base = find(rows, "cma", "uniform") or find(rows, "cma", "hot47")
    if not base:
        params = "<p>默认 CMA 运行没有写下参数。</p>"
    else:
        params = table(
            ["参数", "CLI", "有效值", "含义"],
            [
                ["E", base.get("cma_epoch"), base.get("cma_epoch"), "报告和授权的周期"],
                ["L", base.get("cma_ctrl_latency"), base.get("cma_ctrl_latency"), "报告和授权的控制延迟，必须大于 0"],
                ["Sat", base.get("cma_refuse"), base.get("cma_refuse_eff"), "每 16 拍的拒绝阈值，运行时按 epoch 缩放"],
                ["Non", base.get("cma_onset"), base.get("cma_onset"), "触发前连续观察的 epoch 数"],
                ["C0", base.get("cma_credits"), base.get("cma_credits"), "成为热点时的信用帽"],
                ["Rhi", base.get("cma_aimd_hi"), base.get("cma_aimd_hi_eff"), "拒绝高于它就把帽减小"],
                ["Rlo", base.get("cma_aimd_lo"), base.get("cma_aimd_lo_eff"), "拒绝不高于它且帽被用尽则加步长"],
                ["Cinc", base.get("cma_cinc"), base.get("cma_cinc"), "加性增加步长"],
                ["Cmin", base.get("cma_cmin"), base.get("cma_cmin"), "信用帽下界"],
                ["Cmax", base.get("cma_cmax"), base.get("cma_cmax"), "信用帽上界"],
                ["Gmax", base.get("cma_gmax"), base.get("cma_gmax"), "每个节点每个 epoch 最多拿到的令牌"],
                ["K", base.get("cma_k"), base.get("cma_k"), "热表容量"],
                ["Toff", base.get("cma_toff"), base.get("cma_toff"), "积压降到这个值以下才考虑退出热点"],
                ["Rel", base.get("cma_release"), base.get("cma_release"), "连续多少个安静 epoch 后退出热点"],
                ["flat", base.get("cma_flat"), base.get("cma_flat"), "0 表示先在源宏之间 max-min，再在宏内轮询"],
            ],
        )
    return (
        cma_diagrams()
        + "<p>宏是一条环。源和目的同行则源宏是这条 H 环，同列则是这条 V 环，否则源宏是源所在的 H 环，因为 XY 先离开行环。"
        "检测器看的是 sink 自己在请求平面上的 NI：任一 NI 的 m_isOutFull 置位，这个 epoch 的拒绝计数加一。"
        "读的请求平面是 REQ，写的请求平面是 DATA。</p>"
        "<p>节点在时刻 t 发出报告，仲裁器在 t+L 收到。已经到达的报告按顺序全部应用。"
        "授权在决定之后再等 L 拍才在源端生效。令牌是用掉或者作废：下一批授权到达时，没用完的令牌被清掉。"
        "响应不查令牌。请求带着 1 位 credited 头，sink 在回程上把这一位原样送回来。</p>"
        "<p>热表最多 K 项。窗口攒满 Non 个 epoch、拒绝和达到 Non×Sat、并且表还没满，才把 sink 标成热点，信用帽设成 C0。"
        "热点上积压不高于 Toff、拒绝低于 Sat/2，连续 Rel 个 epoch，就退出。"
        "AIMD：拒绝高于 Rhi 则把帽减八分之一，拒绝不高于 Rlo 且上一轮帽被用尽则加上 Cinc，帽夹在 Cmin 和 Cmax 之间。</p>"
        "<p>授权分两级。中央对源宏做 max-min，每个宏的需求上限是请求节点数乘 Gmax；宏内再轮询，每个节点每个 epoch 不超过 Gmax。"
        "节点进宏、宏上环，仍由 i-tag 和 e-tag 把关。</p>"
        f"<pre>{esc(PSEUDO)}</pre>"
        + params
    )


def space_overview(rows, area):
    cs24 = find(rows, "cmaspace", "hot24")
    cs47 = find(rows, "cmaspace", "hot47")
    c24 = find(rows, "cma", "hot24")
    c47 = find(rows, "cma", "hot47")
    if not all(finished_closed(r) for r in (cs24, cs47, c24, c47)):
        return ""
    g24 = shorten(c24["makespan"], cs24["makespan"])
    g47 = shorten(c47["makespan"], cs47["makespan"])
    cost = ""
    if area and area.get("cmaspace"):
        dlt = area["cmaspace"]["delta_vs_cma_with_tags"]
        model = ((area.get("arbitration") or {}).get("model") or {}).get("cmaspace") or {}
        cost = (
            f"面积相对 CMA 加标签多 {dlt['bits']} bit，占报文存储 {dlt['fraction_of_storage']*100:.2f}%。"
            f"路径分裂多一次比较，环路是 {model.get('loop', 33)} 拍，"
            f"最坏触发响应是 {model.get('onset_response', 97)} 拍。"
        )
    cap_s = space_cap_sentence(rows)
    return (
        f"<p>CMA+space 在 CMA 之上按热点 sink 分流。热点 24 的 makespan 相对 CMA 缩短 {pct(g24)}，"
        f"热点 47 缩短 {pct(g47)}。{cost}"
        f"{cap_s}"
        "收益依赖路由提示补丁，并且备用路径被 B_space 界住。</p>"
    )


def space_conclusion(rows, area):
    text = space_overview(rows, area)
    if not text:
        return ""
    # overview already wraps a paragraph; the conclusion stays one paragraph.
    inner = text.replace("<p>", "").replace("</p>", "")
    return " " + inner


def stalled_row(row):
    if not row:
        return False
    if row.get("frozen") is True:
        return True
    return row.get("exit_code") == 5


def ms_or_stall(row):
    if finished_closed(row):
        return str(int(row["makespan"]))
    if stalled_row(row):
        return f"停滞（{row.get('completed')}）"
    if row and row.get("exit_code") not in (0, None):
        return f"未完成 {row.get('completed')}"
    return "—"


def vic_or_stall(row):
    if stalled_row(row):
        return f"停滞（{row.get('completed')}）"
    if finished_closed(row) and row.get("victim_makespan") is not None:
        return str(int(row["victim_makespan"]))
    return "—"


def gp_or_stall(row):
    if stalled_row(row):
        return f"停滞（{row.get('completed')}）"
    if finished_open(row):
        return num(row.get("goodput_GBps"), 0)
    return "—"


def space_pick(rows, case):
    return (
        find(rows, "doc", case),
        best_dist(rows, case),
        best_cap(rows, case),
        find(rows, "cma", case),
        find(rows, "cmaspace", case),
        find(rows, "distspace", case),
    )


SPACE_HEADERS = ["流量", "文档默认", "最好 dist", "最好 distcap", "CMA", "CMA+space", "distspace"]


def space_structure_svg():
    p = [f'<svg viewBox="0 0 1180 640" width="100%" xmlns="http://www.w3.org/2000/svg">{SVG_DEFS}']
    gx = lambda c: 48 + c * 54
    gy = lambda r: 86 + r * 46
    p.append(svg_text(250, 28, "热点 sink 在 AIC 0。响应可以留在拥塞的 H0，也可以先走 V0", 14, weight="bold"))
    for r in range(6):
        hot = r == 0
        p.append(
            f'<line x1="28" y1="{gy(r)}" x2="{gx(7) + 22}" y2="{gy(r)}" '
            f'stroke="{"#e45756" if hot else "#d5dbe3"}" stroke-width="{6 if hot else 2}"/>'
        )
        p.append(svg_text(16, gy(r) + 4, f"H{r}", 11, fill="#e45756" if hot else "#777"))
    for c in range(8):
        hot = c == 0
        p.append(
            f'<line x1="{gx(c)}" y1="58" x2="{gx(c)}" y2="{gy(5) + 24}" '
            f'stroke="{"#54a24b" if hot else "#e4e7ee"}" stroke-width="{6 if hot else 2}"/>'
        )
        p.append(svg_text(gx(c), 50, f"V{c}", 11, fill="#54a24b" if hot else "#777"))
    for r in range(6):
        for c in range(8):
            hot = r == 0 and c == 0
            dst = r == 3 and c == 5
            fill = "#e45756" if hot else ("#4c78a8" if dst else "#fff")
            p.append(f'<circle cx="{gx(c)}" cy="{gy(r)}" r="{10 if hot or dst else 5}" fill="{fill}" stroke="#555"/>')
    # P0 response: H0 east, then the destination column south. The H0 lane is the congested one.
    p.append(
        f'<polyline points="{gx(0) + 12},{gy(0) - 14} {gx(5)},{gy(0) - 14} {gx(5)},{gy(3) - 12}" '
        f'fill="none" stroke="#e45756" stroke-width="2.6" marker-end="url(#ar)"/>'
    )
    # P1 response: V0 south, then H3 east.
    p.append(
        f'<polyline points="{gx(0) - 12},{gy(0) + 12} {gx(0) - 12},{gy(3) + 14} {gx(5) - 12},{gy(3) + 14}" '
        f'fill="none" stroke="#54a24b" stroke-width="2.6" marker-end="url(#ag)"/>'
    )
    p.append(svg_text(gx(2) + 10, gy(0) - 22, "P0：H0 向东（拥塞 lane）", 12, fill="#e45756", weight="bold", halo=True))
    p.append(svg_text(gx(2) + 20, gy(3) + 32, "P1：V0 向南，再沿 H3 向东", 12, fill="#2f7d32", weight="bold", halo=True))
    p.append(svg_text(gx(0) + 18, gy(0) + 22, "热点 sink", 11, anchor="start", fill="#e45756", weight="bold"))
    p.append(svg_text(gx(5) + 14, gy(3) + 4, "请求方", 11, anchor="start", fill="#4c78a8", weight="bold"))
    p.append(
        svg_box(
            28, 430, 500, 78,
            ["同行或同列只有一条路，不改环。", "不拥堵时 q = 0，响应和请求都留在 P0。", "2 转路径默认关闭；打开会削弱死锁界。"],
            fill="#fff", stroke="#ccc", size=12,
        )
    )
    p.append(
        svg_box(
            28, 522, 500, 92,
            ["红线是默认 XY 的响应，全部挤在 H0。", "绿线是 YX：先离开热点的 V 环，再到请求方所在的 H 环。", "只有走备用路径的 flit 在 V→H 转弯处消耗空间令牌。"],
            fill="#f7f8fb", stroke="#8a97ad", size=12,
        )
    )
    rx = 560
    p.append(
        svg_box(
            rx, 48, 580, 132,
            [
                "每个交换节点的 V→H 侧一个池，B_space = 5",
                "深度等于普通 FIFO，所以这条 FIFO 不会被备用 flit 填满",
                "令牌在发出时消耗；flit 离开该侧时归还",
                "没有令牌就退回 P0。选路本身从不阻塞",
            ],
            fill="#eef6ec", stroke="#54a24b", size=13, title="每交换节点的空间令牌池",
        )
    )
    p.append(
        svg_box(
            rx, 210, 580, 118,
            [
                "交换机数本轮 V→H 离开次数，5 bit，两个平面",
                "下一轮 epoch 报告送到仲裁器，令牌加回池里",
                "请求仍只由 CMA 令牌门控；响应只改路，不会被挡住",
            ],
            fill="#eaf1fb", stroke="#4c78a8", size=13, title="离开计数 → 仲裁器",
        )
    )
    p.append(svg_arrow(rx + 290, 210, rx + 290, 188, "ab", width=2.2))
    p.append(svg_text(rx + 304, 196, "每 E=16 拍上报", 12, anchor="start", fill="#4c78a8"))
    p.append(
        svg_box(
            rx, 360, 580, 150,
            [
                "每个热点 sink 两个分流：响应一个，请求一个，步进 1/8",
                "响应：队列长于 8，且本轮 H 侧注入多于 V 侧，q 上升",
                "请求：V 侧本轮弹出不少于 12（按 16 拍），或拒绝多于 H 侧",
                "q 乘上本轮可分流的 flit 数，再被池里剩余的令牌截断",
            ],
            fill="#fff8ec", stroke="#f0b35c", size=13, title="分流 q_d",
        )
    )
    p.append(svg_text(rx + 290, 540, "控制面和 CMA 同时钟：E = 16，L = 8。数据面仍是 i-tag / e-tag。", 13, fill="#333"))
    p.append(svg_text(rx + 290, 566, "P0 是库里原来的 XY。flit_cbusy = 1 才走 YX。", 13, fill="#333"))
    p.append("</svg>")
    return "".join(p)


def space_sequence_svg():
    xs = {"sink": 160, "sw": 430, "arb": 710, "dst": 980}
    names = {"sink": "热点 sink", "sw": "V→H 交换机", "arb": "仲裁器", "dst": "请求方"}
    p = [f'<svg viewBox="0 0 1120 760" width="100%" xmlns="http://www.w3.org/2000/svg">{SVG_DEFS}']
    for k, x in xs.items():
        p.append(svg_box(x - 78, 12, 156, 36, [names[k]], fill="#e9edf5", stroke="#667", size=13))
        p.append(f'<line x1="{x}" y1="48" x2="{x}" y2="730" stroke="#bbb" stroke-width="1.2" stroke-dasharray="4 4"/>')

    def note(k, y, w, h, lines, fill="#f9f9f9", stroke="#aaa"):
        p.append(svg_box(xs[k] - w / 2, y, w, h, lines, fill=fill, stroke=stroke, size=12))

    note("sink", 70, 250, 64, ["响应要离开", "先看这个池还有没有空间令牌"], "#fff8ec", "#f0b35c")
    note("sink", 160, 280, 78, ["没有令牌", "flit_cbusy 保持 0，退回 P0", "沿 H0 向东，发送不被挡住"], "#fdf3f3", "#e45756")
    p.append(svg_arrow(xs["sink"] + 8, 246, xs["dst"] - 8, 250, "ar"))
    p.append(svg_text(570, 236, "P0：默认 XY，不消耗空间令牌", 12, fill="#e45756", halo=True))
    note("sink", 300, 280, 78, ["有令牌：消耗 1 个", "flit_cbusy = 1，头上置 alt 位", "这是 YX，不是默认 XY"], "#eef6ec", "#54a24b")
    p.append(svg_arrow(xs["sink"] + 8, 386, xs["sw"] - 8, 400, "ag"))
    p.append(svg_text(300, 378, "先上 V 环", 12, fill="#2f7d32", halo=True))
    note("sw", 410, 250, 64, ["在目的行的交换节点", "从 V 侧转到 H 侧"], "#eef6ec", "#54a24b")
    p.append(svg_arrow(xs["sw"] + 8, 482, xs["dst"] - 8, 490, "ag"))
    p.append(svg_text(700, 468, "再沿请求方的 H 环向东", 12, fill="#2f7d32", halo=True))
    note("sw", 530, 260, 64, ["flit 离开 V→H 侧", "离开计数 +1"], "#eaf1fb", "#4c78a8")
    p.append(svg_arrow(xs["sw"] + 8, 602, xs["arb"] - 8, 620, "ab"))
    p.append(svg_text(575, 590, "下一 epoch 的报告，延迟 L = 8", 12, fill="#4c78a8", halo=True))
    note("arb", 630, 280, 64, ["used[池] −= 归还的离开数", "没用完的令牌在下一批到达时作废"], "#eaf1fb", "#4c78a8")
    p.append(svg_text(560, 720, "请求仍然只查 CMA 令牌。响应不会因为空间令牌而停住：没有令牌就走 P0。", 13, fill="#333"))
    p.append("</svg>")
    return "".join(p)


def space_makespan_bars(rows):
    labels = [label for _c, label, _v in CASES]
    series = (
        ("doc", "文档默认", "#4c78a8"),
        ("dist", "最好 dist", "#f58518"),
        ("cap", "最好 distcap", "#54a24b"),
        ("cma", "CMA", "#e45756"),
        ("cmaspace", "CMA+space", "#b279a2"),
        ("distspace", "distspace", "#9d755d"),
    )
    x = np.arange(len(CASES))
    width = 0.13
    fig, ax = plt.subplots(figsize=(10.4, 4.8))
    for i, (key, title, color) in enumerate(series):
        vals = []
        for case, _label, _v in CASES:
            picked = space_pick(rows, case)
            row = {"doc": picked[0], "dist": picked[1], "cap": picked[2], "cma": picked[3], "cmaspace": picked[4], "distspace": picked[5]}[key]
            vals.append(row["makespan"] if finished_closed(row) else np.nan)
        ax.bar(x + (i - 2.5) * width, vals, width, label=title, color=color)
    ax.set_xticks(x)
    ax.set_xticklabels(labels, rotation=18, ha="right")
    ax.set_ylabel("makespan（周期）")
    ax.set_title("闭环读 makespan。distspace 停滞的格子不画柱")
    ax.legend(ncol=3, fontsize=9)
    ax.grid(True, axis="y", alpha=0.3)
    fig.tight_layout()
    return fig


def space_goodput_bars(rows):
    probs = (0.50, 0.75, 1.00)
    series = (
        ("doc", None, "文档默认", "#4c78a8"),
        ("dist", None, "最好 dist", "#f58518"),
        ("cap", 16, "distcap N=16", "#54a24b"),
        ("cma", None, "CMA", "#e45756"),
        ("cmaspace", None, "CMA+space", "#b279a2"),
    )
    x = np.arange(len(probs))
    width = 0.15
    fig, ax = plt.subplots(figsize=(8.6, 4.4))
    for i, (scheme, cap, title, color) in enumerate(series):
        vals = []
        for p in probs:
            if scheme == "dist":
                # Open-loop "best dist" is the default i64/e10 row; the grid is closed-loop.
                row = find(rows, "dist", op="read", p=p)
            else:
                row = find(rows, scheme, op="read", p=p, dst_cap=cap)
            vals.append(row["goodput_GBps"] if finished_open(row) else np.nan)
        ax.bar(x + (i - 2) * width, vals, width, label=title, color=color)
    ax.set_xticks(x)
    ax.set_xticklabels([f"p={p:.2f}" for p in probs])
    ax.set_ylabel("Goodput (GB/s)")
    ax.set_title("开环读 goodput。distspace 在这些点上停滞，不进图")
    ax.legend(ncol=3, fontsize=9)
    ax.grid(True, axis="y", alpha=0.3)
    fig.tight_layout()
    return fig


def space_compare_table(rows):
    body = []
    for case, label, _v in CASES:
        doc, dist, cap, cma, cs, ds = space_pick(rows, case)
        body.append([label, ms_or_stall(doc), ms_or_stall(dist), ms_or_stall(cap), ms_or_stall(cma), ms_or_stall(cs), ms_or_stall(ds)])
    for case, label, _v in CASES:
        doc, dist, cap, cma, cs, ds = space_pick(rows, case)
        body.append(["受害 " + label, vic_or_stall(doc), vic_or_stall(dist), vic_or_stall(cap), vic_or_stall(cma), vic_or_stall(cs), vic_or_stall(ds)])
    for p in (0.50, 0.75, 1.00):
        cells = [f"开环 p={p:.2f}"]
        for scheme, cap in (("doc", None), ("dist", None), ("distcap", 16), ("cma", None), ("cmaspace", None), ("distspace", None)):
            cells.append(gp_or_stall(find(rows, scheme, op="read", p=p, dst_cap=cap)))
        body.append(cells)
    return table(SPACE_HEADERS, body)


def space_sensitivity(rows):
    base_cases = ("uniform", "hot24", "hot47")
    variants = (
        ("default", "默认 B=5，步长 1/8"),
        ("b3", "B_space = 3"),
        ("b8", "B_space = 8，超过普通 FIFO 深度 5"),
        ("q2", "q 步长 2/8"),
    )
    body = []
    deltas = []
    for variant, title in variants:
        cells = [title]
        for case in base_cases:
            row = find(rows, "cmaspace", case, variant=variant)
            base = find(rows, "cmaspace", case)
            if not finished_closed(row):
                cells.append(ms_or_stall(row))
                continue
            if variant == "default" or not finished_closed(base):
                cells.append(str(int(row["makespan"])))
            else:
                cells.append(f"{int(row['makespan'])} ({pct(rel(row['makespan'], base['makespan']))})")
                deltas.append(rel(row["makespan"], base["makespan"]))
        ol = find(rows, "cmaspace", op="read", p=1.0, variant=variant)
        base_ol = find(rows, "cmaspace", op="read", p=1.0)
        if stalled_row(ol):
            cells.append(gp_or_stall(ol))
        elif finished_open(ol) and variant != "default" and finished_open(base_ol):
            cells.append(f"{num(ol['goodput_GBps'], 0)} ({pct(rel(ol['goodput_GBps'], base_ol['goodput_GBps']))})")
        elif finished_open(ol):
            cells.append(num(ol["goodput_GBps"], 0))
        else:
            cells.append("—")
        body.append(cells)
    span = ""
    if deltas:
        span = f"表上相对默认的变化落在 {min(deltas):+.1f}%到{max(deltas):+.1f}%。"
    return (
        table(["变体", "均匀", "热点 24", "热点 47", "开环 p=1.0 GB/s"], body)
        + f"<p>{span}B=8 比默认更快，但令牌数超过 FIFO 的普通深度 5，死锁自由不再成立。"
        "仪器测到 B=8 时 V→H FIFO 会停在这个普通深度上几千拍，而 B=5 的峰值占用不超过 5。"
        "P2/P3 大约只占 1% 到 2% 的 flit，makespan 变化大约在 1% 以内，并且会打破死锁界，"
        "所以这里的结果只用 P0/P1。两转和 switch-echo 的令牌归还不能同时打开：离开计数会把不是令牌持有者的 flit 也算进去，令牌就还不回来。</p>"
    )


def space_distspace_text(rows):
    bits = []
    for case, label, _v in CASES:
        row = find(rows, "distspace", case)
        cs = find(rows, "cmaspace", case)
        dist = best_dist(rows, case)
        if stalled_row(row):
            bits.append(f"{label} 停滞，完成 {row.get('completed')}。")
            continue
        if not finished_closed(row):
            bits.append(f"{label} 还没有结果。")
            continue
        parts = [f"{label} 跑完，makespan {int(row['makespan'])}"]
        if finished_closed(cs) and cs.get("makespan"):
            parts.append(f"热点流相对 CMA+space {pct(shorten(cs['makespan'], row['makespan']))}")
        ratios = []
        if row.get("victim_makespan"):
            if finished_closed(cs) and cs.get("victim_makespan"):
                ratios.append(f"相对 CMA+space {row['victim_makespan'] / cs['victim_makespan']:.1f} 倍")
            if finished_closed(dist) and dist.get("victim_makespan"):
                ratios.append(f"相对最好 dist {row['victim_makespan'] / dist['victim_makespan']:.1f} 倍")
        if ratios:
            parts.append("其他核的 makespan " + "，".join(ratios))
        bits.append("，".join(parts) + "。")
    ol_bits = []
    for p in PROBS:
        row = find(rows, "distspace", op="read", p=p)
        if stalled_row(row):
            ol_bits.append(f"p={p:.2f} 停滞（完成 {row.get('completed')}）")
        elif finished_open(row):
            ol_bits.append(f"p={p:.2f} 跑完 {num(row['goodput_GBps'], 0)} GB/s")
        elif row:
            ol_bits.append(f"p={p:.2f} 未完成 {row.get('completed')}")
    return (
        "<p>distspace 是 dist，没有 CMA，再让每个跨环 flit 以 0.5 的概率随机走 P0 或 P1。"
        "没有令牌，也没有上界。热点 24 在 vault 19 上停滞。开环从 p=0.50 起也停滞，更低的注入概率能跑完。"
        "跑完的地方热点流更快，其他核则更差。下面的倍数是从 sweep 里的受害 makespan 算出来的。</p>"
        "<p>" + " ".join(bits) + "</p>"
        "<p>开环读：" + "；".join(ol_bits) + "。</p>"
    )


def space_cap_sentence(rows):
    def closed_delta(case):
        cma = find(rows, "cma", case, endpoint="cap")
        cs = find(rows, "cmaspace", case, endpoint="cap")
        if not (finished_closed(cma) and finished_closed(cs)):
            return None
        return rel(cs["makespan"], cma["makespan"])

    def open_delta(p):
        cma = find(rows, "cma", op="read", p=p, endpoint="cap")
        cs = find(rows, "cmaspace", op="read", p=p, endpoint="cap")
        if not (finished_open(cma) and finished_open(cs)):
            return None
        return rel(cs["goodput_GBps"], cma["goodput_GBps"])

    d24, d47, d46 = closed_delta("hot24"), closed_delta("hot47"), closed_delta("hot47@46")
    g50, g10 = open_delta(0.5), open_delta(1.0)
    if d24 is None or d47 is None or d46 is None:
        return ""
    ol = ""
    if g50 is not None and g10 is not None:
        ol = f"开环则好坏都有（p=0.5 的 goodput {g50:+.1f}%，p=1.0 {g10:+.1f}%）。"
    return (
        "在文档存储精确的 cap 端点上，调参用的 vault 上增益几乎消失"
        f"（热点 24 {d24:+.2f}%，热点 47 {d47:+.2f}%），"
        f"vault 46 仍缩短 {-d46:.1f}%。{ol}"
    )


def space_cap_table(rows):
    body = []
    for case, label in (("hot24", "热点 24"), ("hot47", "热点 47"), ("hot47@46", "热点 47，vault 46")):
        cma = find(rows, "cma", case, endpoint="cap")
        cs = find(rows, "cmaspace", case, endpoint="cap")
        if not (finished_closed(cma) and finished_closed(cs)):
            continue
        body.append([
            label,
            int(cma["makespan"]),
            int(cs["makespan"]),
            f"{rel(cs['makespan'], cma['makespan']):+.2f}%",
        ])
    for p in (0.5, 1.0):
        cma = find(rows, "cma", op="read", p=p, endpoint="cap")
        cs = find(rows, "cmaspace", op="read", p=p, endpoint="cap")
        if not (finished_open(cma) and finished_open(cs)):
            continue
        body.append([
            f"开环 p={p:.1f}（GB/s）",
            num(cma["goodput_GBps"], 0),
            num(cs["goodput_GBps"], 0),
            f"{rel(cs['goodput_GBps'], cma['goodput_GBps']):+.2f}%",
        ])
    if not body:
        return ""
    return (
        "<h3>cap 端点</h3>"
        "<p>cap 把端点存储对齐文档。调参用的 vault 上，CMA+space 相对 CMA 的缩短几乎消失；"
        "vault 46 仍有缩短；开环 goodput 一边低一边高。</p>"
        + table(["流量", "CMA", "CMA+space", "相对 CMA"], body)
    )


def space_seed_window(rows):
    bits = []
    for case, label in (("hot24", "热点 24"), ("hot47", "热点 47")):
        parts = []
        for seed in (1, 3, 7):
            cma = find(rows, "cma", case, seed=seed)
            cs = find(rows, "cmaspace", case, seed=seed)
            if finished_closed(cma) and finished_closed(cs):
                parts.append(f"种子 {seed} {pct(shorten(cma['makespan'], cs['makespan']))}")
        if parts:
            bits.append(label + " 相对 CMA 的缩短：" + "，".join(parts))
    wins = []
    for variant in ("w28", "default", "w36"):
        row = find(rows, "cmaspace", "hot47", variant=variant)
        if finished_closed(row):
            wins.append(str(int(row["makespan"])))
    win_s = ""
    if len(wins) == 3:
        win_s = f"热点 47 在窗口 28/32/36 的 makespan 是 {' / '.join(wins)}。"
    if not bits and not win_s:
        return ""
    return "<h3>种子和窗口</h3><p>" + "。".join(bits) + "。" + win_s + "</p>"


def space_area_table(area):
    if not area or not area.get("cmaspace"):
        return "<p>面积文件里还没有 CMA+space。</p>"
    order = (
        ("doc", "文档默认"),
        ("distributed", "i-tag + e-tag"),
        ("distcap", "distcap + 标签"),
        ("cma", "CMA 自身"),
        ("cmaspace", "CMA+space"),
    )
    body = []
    for key, label in order:
        item = area[key]
        body.append([
            label, item["bits"],
            num(item["fraction_of_storage"] * 100, 3) + "%",
            num(item["ge"], 0),
            num(item["mm2"], 4),
        ])
    tags = area["cma"]["with_itag_etag"]
    body.append([
        "CMA + 标签", tags["bits"],
        num(tags["fraction_of_storage"] * 100, 3) + "%",
        num(tags["ge"], 0),
        num(tags["mm2"], 4),
    ])
    dlt = area["cmaspace"]["delta_vs_cma_with_tags"]
    body.append([
        "CMA+space 相对 CMA+标签", dlt["bits"],
        num(dlt["fraction_of_storage"] * 100, 3) + "%",
        num(dlt["ge"], 0),
        num(dlt["mm2"], 4),
    ])
    return table(["方案", "bit", "占报文存储", "GE", "mm²"], body)


def space_arb_table(area):
    if not area or not area.get("arbitration"):
        return "<p>还没有仲裁时间模型。</p>"
    model = area["arbitration"]["model"]
    measured = area["arbitration"].get("measured_read_hot47") or {}
    body = []
    for key, label in (
        ("doc", "文档默认"),
        ("dist", "dist"),
        ("distcap", "distcap"),
        ("cma", "CMA"),
        ("cmaspace", "CMA+space"),
    ):
        item = model[key]
        meas = measured.get(key) or {}
        body.append([
            label,
            item["decision"],
            item["loop"],
            item["onset_response"],
            num(meas.get("arb_onset_cycles"), 0),
            num(meas.get("arb_token_wait_avg"), 1),
            num(meas.get("arb_token_wait_p99"), 0),
        ])
    return (
        "<p>决策列是算出授权要的拍数。本地方案同一拍做完。CMA 的计算是 ceil(K×14/7) = 16 拍，"
        "环路是 L + 计算 + L = 8+16+8 = 32。最坏触发响应是 4 个 epoch 加上这条环路，4×16+32 = 96。"
        "CMA+space 每个热点 sink 多一次比较，计算是 17，环路是 8+17+8 = 33，最坏触发响应是 4×16+33 = 97。"
        "实测是读、热点 47。从第一次触发到第一次授权，两边都是 8 拍。"
        "请求等 CMA 令牌的时间变长了：平均从 "
        f"{num((measured.get('cma') or {}).get('arb_token_wait_avg'), 1)} 拍到 "
        f"{num((measured.get('cmaspace') or {}).get('arb_token_wait_avg'), 1)} 拍，p99 从 "
        f"{num((measured.get('cma') or {}).get('arb_token_wait_p99'), 0)} 拍到 "
        f"{num((measured.get('cmaspace') or {}).get('arb_token_wait_p99'), 0)} 拍。没触发则为 0。</p>"
        + table(
            ["方案", "决策", "环路", "最坏触发响应", "实测触发到授权", "令牌等待平均", "令牌等待 p99"],
            body,
        )
    )


def space_write_note(rows):
    gaps = []
    same = 0
    checked = 0
    for case, label, _v in CASES:
        a = find(rows, "cmaspace", case, "read")
        b = find(rows, "cmaspace", case, "write")
        if finished_closed(a) and finished_closed(b):
            checked += 1
            if a["makespan"] == b["makespan"]:
                same += 1
            else:
                gaps.append(f"{label} 差 {pct(rel(b['makespan'], a['makespan']))}")
    if not checked:
        return ""
    if same == checked:
        return f"<p>CMA+space 的闭环写和读在 {checked} 个流量上 makespan 逐点相同。</p>"
    return "<p>CMA+space 的写和读不完全相同：" + "，".join(gaps) + "。</p>"


def space_section(rows, area, images):
    algo = (
        "<p>CMA+space 不改 CMA 的信用。它只给热点 sink 的跨环 flit 第二条路。</p>"
        "<ul>"
        "<li>路径只有 P0 和 P1。P0 是原来的 XY，P1 是 YX。同行或同列没有第二条路。默认不用 2 转路径。</li>"
        "<li>每个交换节点的每个 V→H 转弯方向有 B_space = 5 个空间令牌，等于这条 FIFO 的普通深度。"
        "令牌在发出时消耗，flit 离开该交换机的 V→H 侧时归还。计数随下一轮 epoch 报告送回仲裁器。</li>"
        "<li>每个热点 sink 有两个分流，响应一个、请求一个，步进都是 1/8。"
        "响应分流在响应队列长于 8，并且这个 epoch 该 sink 在 H 侧注入多于 V 侧时上升。"
        "请求分流在 V 侧弹出达到每 16 拍 12 个或更多、并且多于 H 侧时上升，V 侧拒绝多于 H 侧时也同样上升。</li>"
        "<li>请求仍然只由 CMA 令牌门控。响应从不被挡住，只是改路。没有空间令牌就退回 P0，所以选路不会把 flit 停住。"
        "不拥堵的流量 q 保持 0，全部走 P0。</li>"
        "</ul>"
    )
    return (
        algo
        + "<h3>结构</h3><div class=\"wrap\">" + space_structure_svg() + "</div>"
        + "<p>左边是 6×8。红线是热点 sink 的响应沿拥塞的 H0 向东，再下到请求方。绿线是 P1：先沿 V0 向南，再沿请求方那一行的 H 环向东。"
        "右边是令牌池和离开计数。计数回到仲裁器，仲裁器按 q_d 把下一轮的备用令牌发出去。</p>"
        + "<h3>时序</h3><div class=\"wrap\">" + space_sequence_svg() + "</div>"
        + "<p>上面一条是没有令牌：响应退回 P0，flit_cbusy 保持 0。下面一条是有令牌：flit_cbusy 写成 1，并带上 alt 位，"
        "先走 V 再走 H。交换机在 V→H 侧数一次离开，下一轮报告把令牌还回来。</p>"
        + space_write_note(rows)
        + "<h3>和基线比</h3>"
        + img(images["space_ms"], "cmaspace makespan")
        + img(images["space_gp"], "cmaspace goodput")
        + "<p>闭环格子是 makespan，中间六行是其他核的 makespan，最后三行是开环读 goodput（GB/s）。"
        "闭环的 dist 列是调参里最短的那个，开环的 dist 列是 i64/e10。"
        "distspace 停滞的格子写完成数，不把它的残值当成 goodput。</p>"
        + space_compare_table(rows)
        + space_cap_table(rows)
        + space_seed_window(rows)
        + "<h3>面积</h3>"
        + space_area_table(area)
        + "<p>CMA+space 的分母仍是 9208×512。增量是离开计数、令牌池、两个分流、节点上的空间令牌，以及每个 flit 上的路径位和 alt 回声位。"
        "q_d 按热点项记两套分流，各 4 bit，K×2×4 = 64 bit。"
        "路径选择是每个 epoch K 次比较，记 K 个 8 位比较器。"
        "侧带是每个交换机每个平面每个 epoch 多一个 5 位离开计数，48×5×2/16 = 30 根共享上行线。</p>"
        + "<h3>仲裁时间</h3>"
        + space_arb_table(area)
        + "<h3>灵敏度</h3>"
        + space_sensitivity(rows)
        + "<h3>distspace</h3>"
        + space_distspace_text(rows)
    )


def main():
    setup_font()
    rows = load_rows(ART / "sweep.json")
    area_path = ART / "area.json"
    area = json.loads(area_path.read_text()) if area_path.exists() else None
    OUT.parent.mkdir(parents=True, exist_ok=True)
    charts = {
        "ol_read_gp": curve(rows, "read", "goodput_GBps"),
        "ol_write_gp": curve(rows, "write", "goodput_GBps"),
        "ol_read_lat": curve(rows, "read", "avg_latency"),
        "ol_write_lat": curve(rows, "write", "avg_latency"),
        "ol_read_offer": curve(rows, "read", "avg_latency_offer"),
        "ol_write_offer": curve(rows, "write", "avg_latency_offer"),
        "makespan": makespan_bars(rows),
        "gain": gain_bars(rows),
        "space_ms": space_makespan_bars(rows),
        "space_gp": space_goodput_bars(rows),
    }
    names = {
        "ol_read_gp": "ol_read_goodput.png",
        "ol_write_gp": "ol_write_goodput.png",
        "ol_read_lat": "ol_read_latency.png",
        "ol_write_lat": "ol_write_latency.png",
        "ol_read_offer": "ol_read_offer.png",
        "ol_write_offer": "ol_write_offer.png",
        "makespan": "closed_makespan.png",
        "gain": "cma_vs_dist.png",
        "space_ms": "cmaspace_makespan.png",
        "space_gp": "cmaspace_goodput.png",
    }
    images = {}
    for key, fig in charts.items():
        b64, path, size = fig_bytes(fig, names[key])
        images[key] = b64
        print(f"png {path.name} {size}")
        if size < 1000:
            raise SystemExit(f"plot {path.name} is only {size} bytes")
    offset = zero_load(rows)
    html = f"""<!DOCTYPE html>
<html lang="zh"><head><meta charset="utf-8"/>
<title>6H8V 3D-DRAM NoC v4</title>
<style>
body {{ font-family: "Noto Sans CJK SC", "Source Han Sans SC", sans-serif; margin: 32px auto; max-width: 1120px; line-height: 1.55; color: #1c1c1c; }}
h1,h2,h3 {{ font-weight: 600; }}
table {{ border-collapse: collapse; width: 100%; margin: 12px 0 24px; font-size: 14px; }}
th,td {{ border: 1px solid #ccc; padding: 4px 8px; text-align: right; }}
th:first-child, td:first-child {{ text-align: left; }}
img {{ max-width: 100%; }}
code, pre {{ background: #f4f4f4; }}
code {{ padding: 0 4px; }}
pre {{ padding: 12px; overflow-x: auto; font-size: 13px; line-height: 1.45; }}
.wrap {{ overflow-x: auto; }}
</style></head><body>
<h1>1×1 Block 6H8V 上的 3D-DRAM NoC</h1>
{overview(rows, area)}
{conclusion(rows, area)}
<h2>闭环读</h2>
{img(images["makespan"], "closed makespan")}
{img(images["gain"], "cma versus dist")}
{closed_table(rows)}
<h2>写</h2>
{write_mirror(rows)}
<h2>本地帽和宏</h2>
{central(rows, area)}
<h2>CMA 设计</h2>
{cma_design(rows)}
<h2>CMA+space</h2>
{space_section(rows, area, images)}
<h2>dist 调参</h2>
{dist_grid(rows)}
<h2>种子</h2>
{seeds_table(rows)}
{window_section(rows)}
<h2>换一个热点位置</h2>
{holdout(rows)}
<h2>开环</h2>
{open_section(rows, images)}
<h2>瓶颈</h2>
{bound_section(rows)}
<h2>灵敏度</h2>
{sensitivity(rows)}
<h2>端点</h2>
{endpoint_section(area)}
<h2>cap 端点</h2>
{cap_section(rows)}
<h2>校正</h2>
{history(rows)}
<h2>面积</h2>
{area_section(area)}
<h2>未完成的运行</h2>
{failure_section(rows)}
<h2>局限</h2>
{limitations(rows, offset)}
<p>表和图的数来自 <code>sweep.json</code>、<code>area.json</code>、<code>sweep_v1_buggy.json</code>、<code>sweep_v3_share8.json</code>，因子表来自 <code>diag/cma_proto_v4/results.json</code>。</p>
</body></html>
"""
    OUT.write_text(html)
    print(OUT)


if __name__ == "__main__":
    main()
