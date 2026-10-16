#!/usr/bin/env python3
"""Write docs/central_arb/report_central_arb_6t1b.html (Chinese, images embedded as base64)."""
import base64
import html
import json
import math
from pathlib import Path

HERE = Path(__file__).resolve().parent
D = json.loads((HERE / "data.json").read_text())
PP = json.loads((HERE / "pareto_points.json").read_text()) if (HERE / "pareto_points.json").exists() else []
OUT = HERE / "report_central_arb_6t1b.html"

NAME = {"none": "无仲裁", "dbid": "DBID", "itag_age": "I-tag age",
        "ca_credit": "CA-Credit", "ca_gislip": "CA-GiSLIP", "ca_rate": "CA-Rate"}
CENTRAL = ("ca_credit", "ca_gislip", "ca_rate")
OPCN = {"read": "读", "write": "写"}
PER_CORE = 512 / 0.6667          # B/ns per core at inject probability 1


def img(name, alt):
    p = HERE / "figs" / name
    if not p.exists():
        return f"<p><em>缺图 {name}</em></p>"
    b = base64.b64encode(p.read_bytes()).decode()
    return f"<img alt='{html.escape(alt)}' src='data:image/png;base64,{b}'>"


def S(scheme, op, key):
    return (D["summary"].get(f"{scheme}/{op}") or {}).get(key)


def pt(scheme, op, prob):
    for q in D["main"].get(f"{scheme}/{op}", []):
        if abs(q["prob"] - prob) < 1e-9:
            return q
    return None


def pct(a, b):
    return (a / b - 1) * 100 if a is not None and b else None


def fmt_pct(v, nd=1):
    if v is None:
        return "-"
    cls = "pos" if v > 0.5 else ("neg" if v < -0.5 else "")
    return f"<span class='{cls}'>{v:+.{nd}f}%</span>"


def num(v, nd=0):
    return "-" if v is None else f"{v:,.{nd}f}"


def gm(vals):
    vals = [v for v in vals if v and v > 0]
    return math.exp(sum(math.log(v) for v in vals) / len(vals)) if vals else 0


loads = sorted({q["prob"] for k, v in D["main"].items() for q in v})

# ---- key numbers ---------------------------------------------------------------------------
best = {}
for op in ("read", "write"):
    base = S("none", op, "peak_goodput")
    cand = {s: S(s, op, "peak_goodput") for s in CENTRAL if S(s, op, "peak_goodput")}
    if cand and base:
        s = max(cand, key=cand.get)
        best[op] = (s, cand[s], pct(cand[s], base))
sat_load = max(loads) if loads else 1
over = [p for p in loads if p >= 1 / 6 - 1e-9]


def p99_cut(op, s):
    out = []
    for p in over:
        a, b = pt(s, op, p), pt("none", op, p)
        if a and b and a.get("p99") and b.get("p99"):
            out.append(pct(a["p99"], b["p99"]))
    return sum(out) / len(out) if out else None


low = min(loads) if loads else None


def lowload_penalty(s, op):
    a, b = pt(s, op, low), pt("none", op, low)
    return (a["lat"] - b["lat"]) if a and b else None


rows_key = []
for op in ("read", "write"):
    if op in best:
        s, v, g = best[op]
        rows_key.append((f"{OPCN[op]}峰值吞吐最优中央方案", f"{NAME[s]}: {v:,.0f} B/ns", fmt_pct(g)))
for s in CENTRAL:
    rows_key.append((f"{NAME[s]} 过载点平均 p99 变化 (读 / 写)",
                     f"{fmt_pct(p99_cut('read', s))} / {fmt_pct(p99_cut('write', s))}", ""))
for s in CENTRAL:
    rows_key.append((f"{NAME[s]} 最轻负载平均延迟增加 (读 / 写, ns)",
                     f"{num(lowload_penalty(s, 'read'))} / {num(lowload_penalty(s, 'write'))}", ""))

# ---- tables ---------------------------------------------------------------------------------
def gain_table():
    out = ["<table><tr><th rowspan=2>读/写</th><th rowspan=2>每核 p</th><th rowspan=2>注入 (B/ns)</th>"
           "<th colspan=3>无仲裁</th>"]
    for s in ("dbid", "itag_age") + CENTRAL:
        out.append(f"<th colspan=3>{NAME[s]}</th>")
    out.append("</tr><tr>")
    out.append("<th>goodput</th><th>avg</th><th>p99</th>")
    for _ in range(5):
        out.append("<th>Δgoodput</th><th>Δavg</th><th>Δp99</th>")
    out.append("</tr>")
    for op in ("read", "write"):
        for p in loads:
            b = pt("none", op, p)
            if not b:
                continue
            out.append(f"<tr><td>{OPCN[op]}</td><td>1/{round(1 / p)}</td><td>{num(b['offered'])}</td>"
                       f"<td>{num(b['goodput'])}</td><td>{num(b['lat'])}</td><td>{num(b['p99'])}</td>")
            for s in ("dbid", "itag_age") + CENTRAL:
                q = pt(s, op, p)
                if not q:
                    out.append("<td>-</td><td>-</td><td>-</td>")
                    continue
                out.append(f"<td>{fmt_pct(pct(q['goodput'], b['goodput']))}</td>"
                           f"<td>{fmt_pct(pct(q['lat'], b['lat']))}</td>"
                           f"<td>{fmt_pct(pct(q['p99'], b['p99']))}</td>")
            out.append("</tr>")
    out.append("</table>")
    return "".join(out)


def summary_table():
    out = ["<table><tr><th>方案</th><th>读峰值 (B/ns)</th><th>vs none</th><th>写峰值 (B/ns)</th><th>vs none</th>"
           "<th>读未饱和上限 (B/ns)</th><th>写未饱和上限 (B/ns)</th><th>面积</th></tr>"]
    for s in D["schemes"]:
        r = S(s, "read", "peak_goodput")
        w = S(s, "write", "peak_goodput")
        out.append(f"<tr><td>{NAME[s]}</td><td>{num(r)}</td><td>{fmt_pct(pct(r, S('none', 'read', 'peak_goodput')))}</td>"
                   f"<td>{num(w)}</td><td>{fmt_pct(pct(w, S('none', 'write', 'peak_goodput')))}</td>"
                   f"<td>{num(S(s, 'read', 'knee_offered'))}</td><td>{num(S(s, 'write', 'knee_offered'))}</td>"
                   f"<td>{D['area'][s]['area']:.3f}</td></tr>")
    out.append("</table>")
    return "".join(out)


def central_stats_table():
    out = ["<table><tr><th>方案</th><th>读/写</th><th>每核 p</th><th>授权等待均值 (ns)</th><th>等待 p99 (ns)</th>"
           "<th>源队列溢出丢弃</th><th>请求消息 (Rate 为速率更新次数)</th><th>授权消息</th><th>DONE 消息</th><th>最大链路在途</th><th>最大 HA 在途</th></tr>"]
    for s in CENTRAL:
        for op in ("read", "write"):
            for p in loads:
                if abs(p - 1 / 8) > 1e-9 and abs(p - 1 / 16) > 1e-9:
                    continue
                q = pt(s, op, p)
                if not q:
                    continue
                out.append(f"<tr><td>{NAME[s]}</td><td>{OPCN[op]}</td><td>1/{round(1 / p)}</td>"
                           f"<td>{num(q.get('wait_mean'), 1)}</td><td>{num(q.get('wait_p99'), 1)}</td>"
                           f"<td>{num(q.get('q_dropped'))}</td><td>{num(q.get('req_msgs') or q.get('rate_updates'))}</td>"
                           f"<td>{num(q.get('grant_msgs'))}</td><td>{num(q.get('done_msgs'))}</td>"
                           f"<td>{num(q.get('max_link_inflight'))}</td><td>{num(q.get('max_ha_inflight'))}</td></tr>")
    out.append("</table>")
    return "".join(out)


def area_table():
    out = ["<table><tr><th>方案</th><th>项</th><th>bits</th></tr>"]
    for s in D["schemes"]:
        parts = D["area"][s]["parts"]
        if not parts:
            out.append(f"<tr><td>{NAME[s]}</td><td>无额外状态</td><td>0</td></tr>")
        for i, p in enumerate(parts):
            out.append(f"<tr><td>{NAME[s] if i == 0 else ''}</td><td>{html.escape(p['term'])}</td><td>{p['bits']:,.0f}</td></tr>")
        out.append(f"<tr class='sum'><td></td><td>合计 / 面积</td><td>{sum(p['bits'] for p in parts):,.0f} / {D['area'][s]['area']:.3f}</td></tr>")
    out.append("</table>")
    return "".join(out)


def pareto_table():
    if not PP:
        return ""

    def frontier(key, better):
        sign = 1 if better == "max" else -1
        pts = [(p["area"], sign * p[key]) for p in PP if p[key]]
        return {(a, v) for a, v in pts
                if not any((a2 <= a and v2 >= v) and (a2 < a or v2 > v) for a2, v2 in pts)}

    f1 = frontier("perf", "max")
    f2 = frontier("p99", "min")
    out = ["<table><tr><th>配置</th><th>面积</th><th>归一化峰值吞吐 (几何平均)</th><th>过载点 p99 (ns)</th>"
           "<th>吞吐 Pareto</th><th>p99 Pareto</th></tr>"]
    for p in sorted(PP, key=lambda x: x["area"]):
        a1 = (p["area"], p["perf"]) in f1
        a2 = (p["area"], -p["p99"]) in f2
        out.append(f"<tr><td>{html.escape(p['name'])}</td><td>{p['area']:.3f}</td><td>{p['perf']:.3f}</td>"
                   f"<td>{num(p['p99'])}</td><td>{'★' if a1 else ''}</td><td>{'★' if a2 else ''}</td></tr>")
    out.append("</table>")
    return "".join(out)


def rtt_table():
    if not D["rtt"]:
        return ""
    out = ["<table><tr><th>方案</th><th>读/写</th><th>RTT (ns)</th><th>goodput</th><th>avg lat</th><th>p99</th></tr>"]
    for s in CENTRAL:
        for op in ("read", "write"):
            rows = sorted([r for r in D["rtt"] if r["scheme"] == s and r["op"] == op], key=lambda r: r["rtt"])
            if not rows:
                continue
            base = pt(s, op, rows[0]["prob"])
            allrows = rows + ([{"rtt": 50.0, **{k: base[k] for k in ("goodput", "lat", "p99")}}] if base else [])
            for r in sorted(allrows, key=lambda r: r["rtt"]):
                out.append(f"<tr><td>{NAME[s]}</td><td>{OPCN[op]}</td><td>{r['rtt']:g}</td>"
                           f"<td>{num(r['goodput'])}</td><td>{num(r['lat'])}</td><td>{num(r['p99'])}</td></tr>")
    out.append("</table>")
    return "".join(out)


CK = D["checks"]
low_ok = all(r["accepted"] is not None and r["done"] is not None and r["accepted"] - r["done"] <= 0.15 * r["accepted"]
             for r in CK.get("low_load", []))

CONCLUSION = (HERE / "conclusion.html").read_text() if (HERE / "conclusion.html").exists() else ""
SECTION_DISCUSS = (HERE / "discussion.html").read_text() if (HERE / "discussion.html").exists() else ""

CSS = """
body{font-family:'Noto Sans CJK SC','PingFang SC','Microsoft YaHei',sans-serif;max-width:1180px;margin:24px auto;padding:0 18px;color:#222;line-height:1.65}
h1{font-size:26px;border-bottom:3px solid #1f77b4;padding-bottom:8px}
h2{font-size:20px;margin-top:34px;border-left:5px solid #1f77b4;padding-left:10px}
h3{font-size:16px;margin-top:22px}
table{border-collapse:collapse;margin:10px 0;font-size:12.5px}
th,td{border:1px solid #ccc;padding:3px 8px;text-align:right}
th{background:#f0f4f8}
td:first-child,th:first-child{text-align:left}
.pos{color:#1a7f37;font-weight:600}.neg{color:#c0392b;font-weight:600}
tr.sum td{background:#fafafa;font-weight:600}
img{max-width:100%;margin:8px 0}
pre{background:#f6f8fa;padding:10px 14px;border-radius:5px;font-size:12.5px;overflow-x:auto}
code{background:#f1f3f5;padding:1px 4px;border-radius:3px}
.box{background:#eef6ff;border-left:4px solid #1f77b4;padding:8px 14px;margin:12px 0}
.warn{background:#fff7e6;border-left:4px solid #e69500;padding:8px 14px;margin:12px 0}
.kv td:first-child{text-align:left}
"""

parts = [f"<!doctype html><html lang='zh-CN'><head><meta charset='utf-8'><title>6 top + 1 bottom 集中仲裁报告</title><style>{CSS}</style></head><body>"]
parts.append("<h1>6 个 top die + 1 个 bottom die：无序流量下的集中仲裁</h1>")
parts.append(CONCLUSION)
parts.append("<h3>关键数字</h3><table class='kv'>" +
             "".join(f"<tr><td>{k}</td><td>{v}</td><td>{g}</td></tr>" for k, v, g in rows_key) + "</table>")

parts.append(f"""
<h2>1. 系统与资源足迹</h2>
<p>仿真对象是本仓库的 C++ 周期模型 (<code>tests/soc_sim</code>)：6 个 top die 挂在 bottom die 0 上。每个 top die 有 2 条 HRing、21 个 CS、10 个核，每核 2 个 AIC 口，
共 <b>60 核</b>。bottom die 有 28 条环、<b>96 个 HA</b>、<b>48 条 3DIO 链路</b> (每 top die 8 条，每条承载 12 个 HA)。每条链路每方向 80 B/ns，一个 512 B 事务占 6.4 ns (32 tick，1 tick = 0.2 ns)，
48 条链路合计 <b>{D['link_cap']:,.0f} B/ns</b> 是单方向的硬上限。</p>
<p>流量是 <code>uniform</code>：每核在 96 个 HA 上均匀随机，开环注入。每核每个 AIC 时钟 (0.667 ns) 以概率 p 产生一个 512 B 事务，
全系统注入率为 60 x 512 x p / 0.667 = 46,080 x p B/ns。读事务的数据方向是 HA 到 AIC，写事务相反。读写分开扫描。</p>
<p>每个事务占用三类资源：它所经过的 <b>3DIO 链路</b> (由 HA 所在分区决定，绑定固定，没有路由选择)、<b>目标 HA</b> (带宽 134 B/ns，tracker 512 个)，以及 bottom 环上的落点端口。
前两类是瓶颈，仲裁器只对它们做预留；落点端口和环内带宽不预留，由环自身的 I-tag / E-tag / swap 处理。</p>
<div class='box'>建模层次：集中仲裁器是<b>准入控制</b>，位于 CA 模型的源端。核产生事务后只进入核内队列，仲裁器在收到请求一个单程延迟后决定放行，授权再经一个单程延迟回到核，核才发送 CHI REQ。
环与 Mux3dio 的所有机制不变。控制面是旁路网络，不占 NoC 带宽，默认 RTT 50 ns，周期 12.8 ns，见第 8 节的局限。</div>
""")

parts.append("""
<h2>2. 参考报告的算法为什么不能原样照搬</h2>
<p>参考报告 <code>report_islip2d_8x6.html</code> 的交叉开关里，冲突域是输出端口的占用区间，一个请求只要在目标输出空闲的那一刻被授权，就能立刻无阻塞穿过，授权就是调度本身。本仓库的 NoC 有两处不同：</p>
<ul>
<li><b>绑定固定。</b>HA 到 3DIO 链路的映射是写死的，核没有“换一条链路”的自由度。iSLIP 的价值是在多个可选输出间打散，这里每个 (核, HA) 只有一个输出，匹配问题退化成<b>在链路和 HA 两个容量约束下做配额分配</b>。</li>
<li><b>环桥有缓冲。</b>授权不保证事务无阻塞到达：它还要穿过 top 环、Mux3dio 和 bottom 环，这些地方有排队。所以不能用“冲突区间”精确建模，只能用<b>周期容量 + 在途信用</b>两个量近似。</li>
</ul>
<p>保留下来的是 iSLIP 的两个思想：每个资源一个授权指针、每个核一个接受指针，指针只在被接受后推进，以保证公平；以及多轮迭代后再补一轮填充。</p>
""")

parts.append("""
<h2>3. 三种集中仲裁算法</h2>
<h3>CA-Credit：在途信用</h3>
<pre>每个 epoch (12.8 ns):
  for core in round_robin(60 cores):
    在核队首的前 look(=4) 个请求里:
      若 link_inflight[link] &lt; L 且 ha_inflight[ha] &lt; H: 授权, link_inflight++, ha_inflight++
    每核每 epoch 最多 2 个授权
收到 DONE (延迟一个单程): link_inflight--, ha_inflight--</pre>
<p>信用上限 L (默认 32) 约等于链路带宽乘以闭环时延。状态最少：96 + 48 个计数器。缺点是信用同时覆盖授权往返、环内排队和 DONE 回传，L 太大不起作用，太小又限制吞吐。</p>
<h3>CA-GiSLIP：两级 iSLIP + 周期容量</h3>
<pre>每个 epoch:
  链路令牌 += epoch / 32 tick, HA 令牌 += epoch / 14.3 tick   (带宽配额)
  cap(res) = min(令牌, 信用 - 在途)
  repeat iters 次:
    grant:  每条链路从 grant 指针起在本 die 的 10 个核里选, 每个 HA 从指针起在全部核 (或 6 个 die) 里选, 数量受 cap 限制
    accept: 核从 accept 指针起选一个同时被链路和 HA 授权的 HA (一致性), 通过后三个指针推进
  fill: 对剩余请求按固定顺序补发, 不动指针
  授权消耗令牌和信用</pre>
<p>旋钮：<code>--ca-iters 0|1|2</code>，<code>--ca-grain core|group</code>。<code>group</code> 让 HA 授权指针指向 6 个 die 之一，在 die 内再轮转，指针从 6 位减到 3 位 (外加 4 位 die 内计数)。</p>
<h3>CA-Rate：周期速率分配</h3>
<pre>每个 rate 周期 (51.2 ns):
  收集每个 (核, 链路) 的需求 = 队列中待授权数 + 本周期到达数
  对每条链路做 max-min 注水: 容量 = 周期长度 / 32 tick, 各核按需求取 min(需求, 公平份额)
  速率经一个 RTT 到达各核
每个 epoch:
  每个 (核, 链路) 令牌桶 += 速率 * epoch / rate 周期 (深度 4)
  令牌 >= 1 的队首请求直接放行, 没有逐事务请求授权往返</pre>
<p>控制面开销最低，没有 per-HA 准入：只保护链路，HA 靠均匀随机分摊。</p>
""")

parts.append("<h2>4. 负载曲线</h2><p>三条曲线横轴都是实际注入 (B/ns)，灰线是 48 条链路的 3840 B/ns 上限。延迟从核产生事务起算，包含源队列和授权等待。</p>")
parts.append(img("goodput.png", "goodput") + img("lat_avg.png", "avg latency") + img("lat_p99.png", "p99 latency"))
parts.append("<h2>5. 收益</h2>")
parts.append(img("gain.png", "gain"))
parts.append("<h3>峰值吞吐与饱和点</h3>" + summary_table())
parts.append("<h3>逐负载对比</h3><p>Δ 均相对无仲裁，红色表示更差。</p>" + gain_table())
parts.append("<h3>中央方案的授权等待与队列</h3>" + central_stats_table())
parts.append(SECTION_DISCUSS)
parts.append("<h2>6. 控制面往返 RTT 敏感度</h2><p>在注入 p = 1/10 (略高于单方向链路上限的拐点) 上改变 RTT，50 ns 为默认值。</p>" + img("rtt.png", "rtt") + rtt_table())
parts.append("<h2>7. 面积与 Pareto</h2>")
parts.append("<p>面积沿用仓库的 <code>1 + 状态位/1e5</code> 代理，函数是 <code>makespan_report.central_area_components</code>，按 60 核 / 96 HA / 48 链路折算。"
             "三个中央方案共享一项核内请求队列 (60 核 x 64 项 x 8 位 = 30,720 位)，这一项占了面积的大头，因为中央方案必须保存等待授权的请求。"
             "DBID 沿用 <code>pareto4_components</code> 公式，I-tag age 的计数按 6 个 top die 放大。</p>")
parts.append(img("area.png", "area") + area_table())
parts.append("<p>Pareto 图的纵轴是读写归一化峰值吞吐的几何平均 (无仲裁 = 1)，右图为过载点 (p = 1/6) 的 p99 延迟。三角形是同一算法的设计变体：CA-Credit 的链路信用，CA-GiSLIP 的迭代数 x 粒度，CA-Rate 的更新周期。</p>")
parts.append(img("pareto.png", "pareto") + pareto_table())
parts.append(f"""
<h2>8. 验证与局限</h2>
<ul>
<li><b>容量违例</b>：所有中央方案运行中，信用越界 / 令牌为负 / 单 epoch 授权超上限的次数合计 <b>{CK['violations_total']}</b>。CA-Credit 最大链路在途 {CK['max_link_inflight']}，最大 HA 在途 {CK['max_ha_inflight']}。</li>
<li><b>低负载完成性</b>：p = 1/16 的所有运行里事务基本完成，完成数 / 接受数见 <code>data.json</code> 的 <code>checks.low_load</code> ({'通过' if low_ok else '未全部通过，见数据'})。</li>
<li><b>无仲裁路径未变</b>：<code>--cc-scheme none</code> 的 4000 周期 6 top 运行，修改前后二进制的 goodput、延迟、接受数和 <code>traffic</code> 全部逐位一致。</li>
<li><b>源队列溢出</b>：核内队列深 64，满了丢弃新到达，与无仲裁路径在 outstanding 上限处丢弃的做法对应；丢弃次数记在 <code>central_traffic.q_dropped</code>。</li>
</ul>
<div class='warn'>
<b>局限</b>
<ul>
<li>控制面是旁路网络，不占 NoC 带宽，也没有消息丢失和仲裁器自身的流水深度；RTT 敏感度只覆盖固定延迟。</li>
<li>预留只覆盖 3DIO 链路和 HA。bottom 环内带宽、落点端口没有预留，环内拥塞仍靠环自身机制。</li>
<li>CA-Rate 没有 per-HA 准入，HA 级热点会放行过多。本报告只测均匀流量，HA 热点是另一个问题。</li>
<li>每个负载点只跑 14,000 个周期 (稳态窗口 20% 到 90%)，单次种子，结果有几个百分点的波动；不同方案的差别小于这个量级时不应下结论。</li>
<li>面积是状态位代理，不含仲裁树的布线和时序，也没有计旁路网络本身。</li>
</ul></div>
</body></html>""")

OUT.write_text("".join(parts))
print("wrote", OUT, f"{OUT.stat().st_size / 1e6:.2f} MB")
