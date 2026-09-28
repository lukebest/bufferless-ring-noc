# Top3 周期级微架构

平均排名（10 个场景，makespan 相同时面积小的在前）里 off 是 2.70，没有可细化的逻辑，按规则跳过。接下来三个是 srcfc 4.40、itag_age 4.50、itag_deficit 4.70。理想化实现保持原样。细化方案用新名字，默认关闭。

排行见 `out/noc_collective11/rank10.html`。对比见 `out/noc_uarch_top3/compare.html`。

面积用下面的位宽除以 100000 再加 1，替换原来的面积代理。标注「推断」的宽度和延迟不在 topology / noc_setup / flowcontrol_setup / hardware_setup 里。

## srcfc_ua

写方向在源端用定点数令牌桶，替换 `CongestionCtrl` 里的 double 速率和一次放行 8 个的突发。读方向仍只用实验流控参数 112/2/3/16/64 的环上令牌桶，和理想化 srcfc 相同。实验流控不是文档里的 `--flow-control on`。

```mermaid
flowchart LR
    rate["rate Q0.8 = 224"] --> acc["12-bit 累加器"]
    acc --> bucket["桶深 16"]
    bucket --> admit["每次准入 1"]
```

状态机：rate 固定为 224/256（即 112/128，与实验额度相同，也与理想化 srcfc 的 adaptive_cap 相同），不看均值，所以不需要加法树。每个 AIC 时钟沿累加器加 rate。累加器满 256 且桶未满时，减 256 并加 1 个令牌。每次准入消耗 1 个令牌。

| 寄存器 | 位宽 | 来源 |
|---|---:|---|
| 环上令牌与额度 | 46 / AIC | 与理想化 srcfc 代理相同，实验流控 |
| rate | 9（0..256） | 112/128 精确落到 Q0.8 |
| acc | 12（饱和 4096） | 推断 |
| tokens | 5（0..16） | 桶深 16，推断；理想化是突发 8 |

写路径成员按 120 个 AIC 计。位数 = 120×(46+9+12+5) = 8640。面积 1.0864。理想化 srcfc 面积代理是 1.0552；多出来的是定宽累加器和桶。

`CongestionCtrl` 里的每 die 加法树（级数 `ceil(log2(n))`，每级 1 拍，推断）给 deficit 和 AIMD/HAT/ECN/tagwin 的 `_ua` 版本使用。这些方案不在 Top3 里，已实现但没有跑。

## itag_age_ua

`itagUarch` 默认 false。为 true 且 `itagPolicy=1` 时，`TCsHighWay::wantItagUarch` 用 16 位饱和年龄，不再把等待时间当成无限宽整数。阈值仍是 `itagThreshold * itagAgeBoost`。年龄 = min(now - checked_time, 65535)。年龄达到阈值且本 CS 上活着的 i-tag 少于 `itagMaxTags`（本方案为 2）才发 tag。

```mermaid
flowchart LR
    flit["本地 flit"] --> age["16-bit 年龄"]
    age --> cmp["与 threshold*boost 比较"]
    live["8-bit 在途 tag 数"] --> cmp
    cmp --> tag["打 i-tag"]
```

| 寄存器 | 位宽 | 来源 |
|---|---:|---|
| 年龄 | 16 | 推断，饱和到 65535 |
| 在途 tag | 8 | 推断；方案上限 itagMaxTags=2 |

CS 数沿用原来 i-tag 面积代理的 2×21 = 42。位数 = 42×(16+8) = 1008。面积 1.0101。理想化 itag_age 是 1.0168。

## itag_deficit_ua

`itagPolicy=2` 且 `itagUarch` 时，滑窗改成块窗口：窗口长度 `itagWindow`（64）到点后，succ/fail 各饱和到 8 位，然后清零基线。阈值用整数除法：

`thr_eff = tot ? (threshold * 2 * succ) / tot : threshold * 2`

再夹到 `[itagThrMin, threshold*2]`。理想化版本用 double 比例。

```mermaid
stateDiagram-v2
    [*] --> Count
    Count --> Latch: 窗口到期
    Latch --> Count: succ/fail 饱和到 8 位并更新阈值
    Count --> Tag: 等待达到 thr_eff 且未超过 max tags
```

| 寄存器 | 位宽 | 来源 |
|---|---:|---|
| succ | 8 | 推断 |
| fail | 8 | 推断 |
| thr_eff | 16 | 整数除法，推断替换 double |

位数 = 42×(8+8+16) = 1344。面积 1.0134。理想化 itag_deficit 是 1.0605。

块窗口和 8 位饱和会丢掉窗口内超过 255 的计数。`m_itagSatPeak` 只做观测，不参与仲裁。

## 细化前后对比

30 组全部完成（done = expected）。makespan 单位 ns，括号里是细化后减理想化的差值。

| 场景 | srcfc | itag_age | itag_deficit |
|---|---|---|---|
| uniform_read | 4324.0（0） | 4639.2（0） | 4210.0（−173.2） |
| uniform_write | 5215.2（−18.8） | 5466.0（0） | 5000.6（−79.4） |
| hotspot_read | 25974.6（0） | 25821.2（0） | 23782.0（−1780.6） |
| hotspot_write | 14133.2（−19.4） | 14357.2（0） | 14181.2（+3.2） |
| broadcast | 492.0（0） | 492.0（0） | 492.0（0） |
| gather | 537.2（0） | 537.2（0） | 537.2（0） |
| reduce | 537.2（0） | 537.2（0） | 537.2（0） |
| allgather | 1698.0（0） | 1618.6（0） | 1717.2（+40.0） |
| allreduce | 990.6（0） | 990.6（0） | 990.6（0） |
| alltoall | 5315.2（0） | 3920.0（0） | 4763.2（+189.2） |

- **itag_age**：10 个场景全部不变。年龄从来没到 65535，在途 tag 上限也和理想化版本相同，所以 16 位年龄够用，这部分没有精度代价。
- **srcfc**：读方向不走源端令牌桶，所以读场景都不变。写方向把突发 8 改成桶深 16、每次放行 1 个之后，均匀写和热点写各快约 19 ns。
- **itag_deficit**：整数阈值加 8 位块窗口，把 thr_eff 压得更低，i-tag 发得更早。热点读快 1780.6 ns，均匀读快 173.2 ns；alltoall 慢 189.2 ns，allgather 慢 40.0 ns。

平均排名（off 仍然第一，按规则跳过）：

| 名次 | 理想化 | 细化后 |
|---:|---|---|
| 2 | srcfc 4.40 | itag_deficit 4.30 |
| 3 | itag_age 4.50 | itag_age 4.50 |
| 4 | itag_deficit 4.70 | srcfc 4.60 |

Top3 的成员没变，顺序变了：itag_deficit 从第三升到第一，srcfc 从第一降到第三。面积按位宽计算后，itag_age 1.0101、itag_deficit 1.0134、srcfc 1.0864。

e-tag（`etagUarch`：8 位窗口计数）和 DBID（`dbid_ua`：8 项 pending 表、表满反压、4 拍 HA 授权流水，授权走 Rsp 通道）的细化也已实现，默认关闭。它们不在 Top3 里，没有重跑。
