#!/usr/bin/env python3
"""HTML report for the 6H8V 3D-DRAM NoC study."""
import base64
import io
import json
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
ART = REPO / "artifacts/3ddram_soc_sim"
OUT = ART / "report/index.html"


def fig_b64(fig):
    buf = io.BytesIO()
    fig.savefig(buf, format="png", dpi=120, bbox_inches="tight")
    plt.close(fig)
    return base64.b64encode(buf.getvalue()).decode()


def img(b64, alt):
    return f'<img alt="{alt}" src="data:image/png;base64,{b64}"/>'


def load():
    path = ART / "sweep.json"
    rows = json.loads(path.read_text())
    return {r["name"]: r for r in rows}


def curve(rows, op, field):
    fig, ax = plt.subplots(figsize=(7.2, 4.2))
    for scheme, label in (("doc", "Doc default"), ("dist", "i-tag + e-tag"), ("hybrid", "Hybrid")):
        xs, ys = [], []
        for p in (0.05, 0.10, 0.20, 0.35, 0.50, 0.75, 1.00):
            row = rows.get(f"ol_{scheme}_{op}_p{p:.2f}")
            if not row:
                continue
            offered = row["offered"] / max(1, row["cycles"] - 2000) / 48
            xs.append(offered)
            ys.append(row[field])
        ax.plot(xs, ys, marker="o", label=label)
    ax.set_xlabel("Accepted offer rate (txn / core / cycle)")
    ax.set_ylabel("Goodput (GB/s)" if field == "goodput_GBps" else "Average latency (cycles)")
    ax.set_title(("Read" if op == "read" else "Write") + " open loop")
    ax.grid(True, alpha=0.3)
    ax.legend()
    return fig_b64(fig)


def makespan_chart(rows):
    labels, doc, dist, hyb = [], [], [], []
    keys = [("uniform", "uniform")] + [(f"hot{n}", f"incast {n}") for n in (8, 24, 47)]
    fig, axes = plt.subplots(1, 2, figsize=(9.5, 4.2), sharey=True)
    for ax, op in zip(axes, ("read", "write")):
        labels, series = [], {s: [] for s in ("doc", "dist", "hybrid")}
        for key, label in keys:
            labels.append(label)
            for s in series:
                row = rows.get(f"cl_{s}_{op}_{key}")
                series[s].append(row["makespan"] if row else 0)
        import numpy as np
        x = np.arange(len(labels))
        w = 0.25
        ax.bar(x - w, series["doc"], w, label="Doc default")
        ax.bar(x, series["dist"], w, label="i-tag + e-tag")
        ax.bar(x + w, series["hybrid"], w, label="Hybrid")
        ax.set_xticks(x, labels, rotation=15)
        ax.set_title(("Read" if op == "read" else "Write") + " makespan")
        ax.set_ylabel("Cycles")
        ax.grid(True, axis="y", alpha=0.3)
        ax.legend(fontsize=8)
    return fig_b64(fig)


def td(items):
    return "".join(f"<td>{v}</td>" for v in items)


def table(headers, body):
    h = "".join(f"<th>{x}</th>" for x in headers)
    rows = "".join("<tr>" + td(r) + "</tr>" for r in body)
    return f"<table><tr>{h}</tr>{rows}</table>"


def num(v, nd=1):
    if isinstance(v, float):
        return f"{v:.{nd}f}"
    return str(v)


def main():
    rows = load()
    area = json.loads((ART / "area.json").read_text()) if (ART / "area.json").exists() else None
    probe = {}
    for scheme in ("doc", "dist", "hybrid"):
        p = ART / "runs" / f"probe_{scheme}" / "probe.json"
        if p.exists():
            probe[scheme] = json.loads(p.read_text())
    ol_rows = []
    for op in ("read", "write"):
        for scheme in ("doc", "dist", "hybrid"):
            for p in (0.05, 0.10, 0.20, 0.35, 0.50, 0.75, 1.00):
                r = rows.get(f"ol_{scheme}_{op}_p{p:.2f}")
                if not r:
                    continue
                window = max(1, r["cycles"] - 2000)
                ol_rows.append([
                    op, scheme, f"{p:.2f}",
                    num(r["offered"] / window / 48, 3),
                    num(r["goodput_GBps"], 1),
                    num(r["avg_latency"], 1),
                    r["p99_latency"],
                    num(r["ring_util"], 3),
                    r["turn_refuse"],
                    r["fifo_stall"],
                    r["vault_stall"],
                ])
    cl_rows = []
    for op in ("read", "write"):
        for pattern, label in (("uniform", "uniform"), ("hot8", "incast 8"), ("hot24", "incast 24"), ("hot47", "incast 47")):
            base = rows.get(f"cl_dist_{op}_{pattern}")
            for scheme in ("doc", "dist", "hybrid"):
                r = rows.get(f"cl_{scheme}_{op}_{pattern}")
                if not r:
                    continue
                speed = ""
                if base and r["makespan"] and scheme != "dist":
                    speed = num(base["makespan"] / r["makespan"], 3)
                cl_rows.append([
                    op, label, scheme, r["makespan"], r["victim_makespan"], r["hot_makespan"],
                    num(r["avg_latency"], 1), r["completed"], r["inflight"], speed,
                ])
    sens = []
    for name, note in (
        ("cl_hybrid_read_uniform", "E=16 L=4 W=32"),
        ("sens_epoch8", "E=8 L=4 W=32"),
        ("sens_epoch32", "E=32 L=4 W=32"),
        ("sens_lat16", "E=16 L=16 W=32"),
        ("sens_w16", "E=16 L=4 W=16"),
        ("sens_w64", "E=16 L=4 W=64"),
    ):
        r = rows.get(name)
        if r:
            sens.append([note, r["makespan"], num(r["avg_latency"], 1), r["completed"]])
    area_html = ""
    if area:
        area_html = table(
            ["方案", "附加 bit", "相对报文存储", "mm2"],
            [
                ["分布式 i-tag/e-tag", area["distributed"]["bits"],
                 num(area["distributed"]["fraction_of_storage"] * 100, 3) + "%",
                 num(area["distributed"]["mm2"], 4)],
                ["混合仲裁", area["hybrid"]["bits"],
                 num(area["hybrid"]["fraction_of_storage"] * 100, 3) + "%",
                 num(area["hybrid"]["mm2"], 4)],
                ["混合相对分布式的增量", area["hybrid"]["extra_bits_over_distributed"],
                 num(area["hybrid"]["extra_fraction"] * 100, 3) + "%", ""],
            ],
        )
    probe_html = table(
        ["方案", "路径对", "已是 XY", "SpecialRoute 修正", "未找到"],
        [[s, p.get("pairs"), p.get("already_xy"), p.get("fixed"), p.get("miss")] for s, p in probe.items()],
    ) if probe else ""
    html = f"""<!DOCTYPE html>
<html lang="zh"><head><meta charset="utf-8"/>
<title>6H8V 3D-DRAM NoC 仿真报告</title>
<style>
body {{ font-family: "Noto Sans CJK SC", "Source Han Sans SC", sans-serif; margin: 32px auto; max-width: 980px; line-height: 1.55; color: #1c1c1c; }}
h1,h2 {{ font-weight: 600; }}
table {{ border-collapse: collapse; width: 100%; margin: 12px 0 24px; font-size: 14px; }}
th,td {{ border: 1px solid #ccc; padding: 4px 8px; text-align: right; }}
th:first-child, td:first-child {{ text-align: left; }}
img {{ max-width: 100%; }}
code {{ background: #f4f4f4; padding: 0 4px; }}
</style></head><body>
<h1>1×1 Block 6H8V 上的 3D-DRAM NoC</h1>
<p>仿真器是 <code>tests/3ddram_soc_sim</code>，直接驱动仓库 <code>src/</code> 里的 ChiRingFabric（<code>TMultiRing</code>）。拓扑参数只取自交接文档 <code>docs/NETWORK_TOPOLOGY_HANDOFF_1X1.md</code>。每个 AIC 上方叠一只 DRAM vault：固定访问 40 周期，带宽 256 GB/s（64 B、2 GHz 下为 2 flit/周期），响应队列深度 32。</p>

<h2>文档到库的映射</h2>
{table(["文档对象", "库里的做法"], [
    ["6 条 H ring、8 条 V ring", "ring_cnt 14，Hring_cnt 6，HalfRing"],
    ["H 一圈 50、V 一圈 58", "链路权重之和使库的 oneCycleLatency 分别为 50 和 58"],
    ["48 个 AIC，各挂行环和列环", "1×2 ConnectDev，端口 0–47"],
    ["48 个 InnerSwitch", "每个交叉点一个 ConnectPoint；innerSwitchEn 打开后每侧 4 级流水、方向 FIFO 深度 7（普通准入 5，扩展 2）"],
    ["DATA / REQ 两个平面", "Dat 通道和 Req 通道。Rsp、Snp 空闲，不计入带宽和面积"],
    ["ring-aware XY", "库的自动选路偏 YX 的路径用 SpecialRoute 改成先 H 后 V"],
    ["发送 FIFO 4，接收 10，每拍最多取 2", "每方向 outputBufferDepth 4；两个 attachment 各 5，端点每拍最多取 2 个 flit"],
])}
<p>和文档不一致、需要单独记住的地方：库没有单一的深度 10 接收 FIFO，接收缓冲按两个 attachment 拆成 5+5。InnerSwitch 在库里是环两侧各一个 ChangeRing 站点，不是一个四输入对象；两侧合起来仍是 4 条输入流水和 4 个方向 FIFO。HalfRing 的一圈延迟用库自己的公式 <code>2×权重和+2</code> 校准到 50/58，链路的逐跳流水深度仍是库的 <code>latency+1</code>，所以空载包延迟不等于文档的 slot 距离。e-tag 的保留槽数在库里被夹到至少 1，文档配置用 <code>etagReserveCycle 0</code> 让它几乎发不出去；i-tag 用阈值 1000000 关掉。</p>
{probe_html}

<h2>事务</h2>
<p>读：请求走 REQ 平面从 src 到 dst，vault 等待 40 周期，数据走 DATA 平面返回。写：数据走 DATA 平面到 dst，vault 写入后再从 REQ 平面回一个 ack。本地 vault 不走 NoC。响应队列满时 vault 停止从接收缓冲取包，反压回到环上。</p>

<h2>开环：注入率与 goodput</h2>
<p>每个核每拍以概率 p 产生一个均匀目的事务。源端同时只留一个 pending，多出来的注入记入 offered 并丢弃。曲线横轴是测量窗里的实际 offer 速率。测量窗是第 2000 拍之后的 8000 拍。</p>
{img(curve(rows, "read", "goodput_GBps"), "read goodput")}
{img(curve(rows, "write", "goodput_GBps"), "write goodput")}
{img(curve(rows, "read", "avg_latency"), "read latency")}
{img(curve(rows, "write", "avg_latency"), "write latency")}
{table(["操作", "方案", "p", "offer/core", "goodput GB/s", "平均延迟", "p99", "环占用", "turn refuse", "FIFO stall", "vault stall"], ol_rows)}

<h2>开环瓶颈</h2>
<p>p ≤ 0.20 时，文档配置和 i-tag/e-tag 完全重合：延迟停在 92–94 周期，goodput 随 offer 线性上升，p = 0.20 时约 1232 GB/s。turn refuse、FIFO stall、vault stall 都是 0，环占用 0.16。这个区间没有拥塞，i-tag 阈值 64 不会触发，e-tag 也没有可保留的满队列。</p>
<p>拐点在 p = 0.35 附近。读的文档配置 goodput 到 1340 GB/s 后，p = 0.50 掉到 2.5 GB/s；写要再高一点，分布式方案在 p = 0.35 仍有 1555 GB/s，p = 0.50 也掉到个位数。掉下去的时候 turn refuse 和 FIFO stall 到几十万，环占用卡在 0.25–0.36，完成数不再增加。vault stall 同时出现，但数量比换环拒绝少一个量级。均匀流量的第一瓶颈是 InnerSwitch 的方向 FIFO（普通准入 5）以及两侧站点之间只有 1 个 flit 的头信用：环被填满以后没有空槽把队首注进目的环，信用不回来，流水线停住，同一条环上本来能直达的包也被堵住。</p>
<p>读比写先垮。读的数据在回程，从目的列环注入，和还没换环的请求抢 V ring；写的回程只是一个 ack。低负载下两者几乎一样，因为都是一个数据 flit 加一个控制 flit，走同一条 XY 路径，空载延迟里有 40 周期是 vault。</p>

<h2>闭环 makespan</h2>
<p>每核 512 个事务，在飞窗口 32。热点是一只 vault 上的 incast：8、24、47 个源核把全部事务打向 vault 0，其余核保持均匀。victim makespan 是非热点源的最后完成时间。</p>
{img(makespan_chart(rows), "makespan")}
{table(["操作", "流量", "方案", "makespan", "victim", "hot", "平均延迟", "完成", "在飞", "相对分布式"], cl_rows)}

<h2>混合仲裁</h2>
<p>宏节点是一条环。跨环事务在注入前要拿到从源宏节点到目的宏节点的令牌。同一条环上的事务不经过仲裁器。每个 epoch，仲裁器按目的列环做 max-min：容量取 epoch 长度和该交叉点剩余扩展槽的较小值。令牌延迟 <code>ctrl_latency</code> 拍后生效，同时在源行、目的列的 InnerSwitch 上预留一个转向槽。i-tag 仍负责源核注入到源环，e-tag 仍负责从目的环弹射到目的核。</p>
{table(["参数", "makespan", "平均延迟", "完成"], sens)}
<p>测到的结果和“热点上应该更快”相反。均匀读的 makespan：文档配置 2046 周期，i-tag/e-tag 1977 周期，混合仲裁 12652 周期。均匀写是 1959、1919、12045。incast 8/24/47 上混合仲裁的 makespan 分别约为文档配置的 2.2 倍、1.5 倍和 1.3 倍，victim 被拉得更长：读 incast 47 的那个非热点核在文档配置下 7021 周期完成，混合仲裁要 37664。i-tag/e-tag 和文档配置的 makespan 在所有闭环点上相差不到 4%。混合仲裁的令牌要等一个 epoch 加侧带延迟，注入被串行化，环还没满就把吞吐打下去；开环里它在 p = 0.10 就已经进入 FIFO stall。</p>
<p>参数扫描（均匀读）说明这个开销去不掉：epoch 32 的 makespan 是 12256，只比 epoch 16 的 12652 好一点；侧带延迟从 4 改到 16，makespan 从 12652 到 12710。epoch 8 和窗口 64 在 20 万周期内没有跑完（分别完成 6087 和 5876 个事务），预约信用和在飞窗口叠在一起把换环站锁死。</p>
<p>面积增量是每核每目的环的令牌计数、每个交叉点的预约信用，以及仲裁器里 48×8 的比较器。性能上没有换回这笔开销。</p>
{area_html}
<p>面积假设：1.5 GE/bit，0.5 µm²/GE。这不是交接文档里的数，只用来把 bit 数换成量级。报文存储分母是文档的每平面 4604 个 512-bit 表项。</p>

<h2>局限</h2>
<ul>
<li>HalfRing 的逐跳延迟是库的链路模型，没有逐 slot 复现文档的 50/58 个物理槽。</li>
<li>接收 FIFO 是 5+5，不是一个共享的 10。</li>
<li>混合仲裁的预约只覆盖扩展区准入，不保证目的环上一定有空槽。</li>
<li>结果是这个 harness 的输出，不是硅片测量。</li>
</ul>
</body></html>
"""
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(html)
    print(OUT)


if __name__ == "__main__":
    main()
