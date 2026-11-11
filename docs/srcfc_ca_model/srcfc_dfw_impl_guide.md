# srcfc_dfw 实现指南：原理、微架构与周期级实现规格

> 版本 2026-11-11（对应 `srcfc_dfw_design.md` 的 v2 定稿）· 面向读者：在**另一个 SoC 的周期精确（cycle accurate, CA）模型**中实现 srcfc_dfw 的编码 agent
> 本文自包含：不需要访问本仓库其他文件即可完成实现。文中的 C++ 参考实现（§6）与单测（§10）已在本仓库用 clang++ 和 g++ 编译并通过；参考实现与本仓库仿真器的语义由差分测试逐拍核对过（§9.7）。
> 本仓库的原始资料（仅供追溯，不要求读）：`docs/srcfc_ca_model/srcfc_dfw_design.md`（方案、结果、面积、硬件确认）、`docs/srcfc_ca_model/srcfc_dfw/`（本文 §6、§10 的源文件与差分测试）、`srcfc_pcb_impl_guide.md`（读侧前身）、`tests/soc_sim/platform/TrafficGen.h`、`LinkBusyWindow.h`、`Mux3dio.h`、`Endpoint.h`。

---

## 0. 给实现 agent 的阅读与工作规则（必读）

1. **按顺序读完 §1–§5 再写代码。** §1–§3 讲"为什么"，§4–§5 讲"每一拍做什么"，§6 是可直接复制的代码，§7 是集成步骤。
2. **"必须 / 禁止"是硬约束。** 文中标 **必须** 的条目不能省略或改写；标 **禁止** 的做法一律不做。
3. **默认关闭。** 所有新逻辑由一个开关 `enabled` 控制，默认 `false`。关闭时，模型的所有输出必须与改动前**逐位相同**（包括前瞻：关闭时发射顺序必须是原来的顺序）。
4. **复制 §6 的头文件，不要重写。** 只允许改 namespace 与参数来源；不要"顺手优化"其中任何一行。文中几处看起来不对称的比较（§4.5）是验证过的语义，不是笔误。
5. **不要发明目标模型里没有的 API。** 找不到 §7.1 的任一落点时，停下来写报告说明看到了什么，不要猜。
6. **小步提交，每步编译、每步跑 §9 的检查。** 一步不过，不进入下一步。建议顺序：读侧（等同 pcb 按拍）→ 写侧 → COC 标记与 L1.5 窗口 → 前瞻 16。
7. **作用范围**：所有返回数据的读、所有写。snoop、无数据请求、其他已有流控不动。验证过的配置**不带** srcfc 的顶层环静态限速（底座 off）；目标模型里若有等价的静态限速，dfw 打开时按 §5.1 的"底座"一行处理。
8. **标 ⚠ 的条目等硬件确认**（汇总在 §14.2）。实现时按本文写的语义做，并在报告里写明目标模型的实际情况。

---

## 1. 背景与要解决的问题

### 1.1 系统形态（本仓库建模的 SoC，作为术语基准）

```
  top die ×6（每 die 10 个 AI core，每 core 2 个 AIC 请求端口；8 条 3DIO 链路 link0..link7；
              每 die 16 个 COC 端口，带 L1.5）
      │  读 REQ、写 REQ、写 DAT 下行 ↓        ↑ 读 DAT、写 Comp 上行（64 B 一拍；512 B = 8 拍）
  3DIO Mux（die-to-die 链路，DAT 每方向 80 B/ns，Mux 时钟 2.5 GHz）
      │
  bottom die（96 个 HA，带 L2；HBM 每 HA 134 B/ns、延迟 100 ns；HA→链路为分块映射：每 12 个 HA 走同一条链路）
```

- **请求方**：top die 上的 AIC 端口（或与之相连的 NI），时钟 1.5 GHz（0.667 ns/拍）。每核在途上限：读 512 笔、写 256 笔。
- **两类读**：跨 3DIO 去 bottom die 的读（L2 命中约 100 ns 往返，HBM miss 约 204 ns），以及在本 die COC 的 L1.5 命中的读（约 40 ns，不过 3DIO，COC 每端口 160 B/ns）。**AIC 发射时不知道一笔读会走哪条路**，只有 COC 知道它命中了 L1.5（已确认）。
- **链路组 G**：一笔读按地址映射到 3DIO 链路 G；同 die 的 COC 端口 `0x40+2G`、`0x41+2G` 与链路 G 同组。AIC 按地址查表就能得到 G，与这笔读最后是否命中 L1.5 无关。
- **瓶颈**：跨 3DIO 的用例全部卡在 3DIO 某个方向的 DAT（读卡上行、写卡下行）；hotspot 时是热点 HA 所在的那条链路；L1.5 用例卡在 COC。

术语映射（实现时把左列换成目标模型里的对应物）：

| 本文术语 | 含义 | 目标模型中可能叫 |
| --- | --- | --- |
| AIC 端口 / core | 发读写请求的源（请求方 RN） | RN-F/RN-I 端口、DMA 引擎、cluster port、NI |
| 3DIO 链路 L | 跨 die 读写必经的、会成为瓶颈的共享链路 | D2D link、chiplet bridge、UCIe lane group |
| 3DIO 顶侧 | 链路在**请求方一侧**的端点 | link TX/RX 适配器、bridge 的 near-side |
| COC | 本 die 上带 L1.5 的完成方，读命中时直接回数据 | 近端 cache slice、system cache 的本地 bank |
| 链路组 G | 按地址映射到的链路号；同组的 COC 端口与链路 G 对应 | 地址交织 / 路由表的组号 |
| HA | bottom die 上的完成方 | HN-F / SN / memory controller |
| 拍（beat） | 64 B 数据 flit | CompData beat、R/W-channel beat |
| CBusy / CBusy 源 | DAT flit 上的 2 bit 拥塞字段 / 写入者编码 | CHI `CBusy`；源编码字段或 DataSource 一类字段 |
| Comp | 写的完成响应（完成方收齐写数据之后发出） | CHI `Comp`、AXI `B` |

### 1.2 现有方案的缺口（本仓库 n=3 同种子配对实测，对无流控 off 的 makespan %）

| 问题 | 实测 | 原因 |
| --- | --- | --- |
| (a) srcfc 的顶层环静态限速拖累双向流量 | srcfc 在 512 B 读写 1:1 上 +9.1%，均匀写 +6.5% | 限速对读写都生效，而瓶颈在 3DIO，不在顶层环 |
| (b) pcb 的窗口按笔数计，对 64 / 128 B 不对 | pcb 在 128 B 读写 +2.7%，其 hotspot 变体 +7.5% | 12 笔 128 B 只有 24 拍，远小于链路时延积；12 笔 512 B 是 96 拍 |
| (c) 写完全没有保护 | 均匀写 off 是下限的 1.44–1.48 倍，pcb 与 srcfc 相同 | 每核同时往同一条链路灌写数据 |
| (d) L1.5 读离下限最远 | 512 B L1.5 读 off 是下限的 2.47 倍，pcb 只 −2.5% | COC 读不过 3DIO，3DIO 的忙信号对它无效 |
| (e) 跨 3DIO 的均匀读收益小 | pcb 在 L2 读 −3.7%，HBM 读 −4.1% | 推测：12 笔/链路的私有窗在均匀时太大，压不住启动段堆积 |

hotspot 读上 pcb 已经做得很好（−34…−41%，下限的 1.03–1.04 倍），新方案不能丢掉这一块。

**目标：一套机制同时覆盖读（跨 3DIO 与 L1.5 两类）、写、所有粒度（64 B–512 B），不需要 AIC 在发射时知道读会不会命中 L1.5。**

---

## 2. 原理

### 2.1 一句话

> **所有在途量都按 64 B 拍计。跨 3DIO 的读沿用 pcb（3DIO 欠拍计数 → CBusy 等级 → 私有窗 P + 只在链路不忙时可借的共享池 S + 保持），但 P 只有 3 笔 512 B；写有每链路私有窗，只有当本核写数据没有堵在端口、且全核写总量不超上限时才能借；COC 在 L1.5 命中的读数据上打一个源编码，AIC 每个链路组记住"最近一拍读数据是否来自 COC"，按它把新读放进单独的 L1.5 窗口；前瞻 16 项让被窗口挡住的队头不拖住整个核。**

### 2.2 为什么按拍计

64 B 读写在笔数窗口下每笔只占 1 拍：窗口按 512 B 定，小粒度流量吃不满链路；按小粒度定，512 B 就超量。静态 4 笔窗口在 512 B L1.5 读上 −24%，但 64 B 读写变成 +154%。按拍计数之后，同一个窗口值对所有粒度都是同一个字节量。AIC 发射时知道每笔的大小（已确认可以按拍计在途）。

### 2.3 跨 3DIO 的读：P 小、S 大、借用受 3DIO 信号门控

- 3DIO 顶侧欠拍计数与 pcb 完全相同：读 REQ 下行 `cnt += 拍数`，读 DAT 上行每拍 `cnt −= 1`，`cnt` 就是链路上已请求、未返回的读数据量（Little 定律：吞吐 × 往返时延）。量化成 0..3 写进读 DAT 的 CBusy，请求方下一拍收到。
- **P = 24 拍**（3 笔 512 B）：hotspot 下每核在热点链路上只在私有窗里堆 3 笔。
- **S = 192 拍 / 核**：单核需要的带宽时延积是 80 B/ns × 100–204 ns ÷ 64 B = 125–255 拍，由池子提供；池子只在链路不忙（`hold == 0`）时可借。
- 门控错误的最坏后果是退化为"每链路 P"，不会死锁、不会饿死。`hold` 一次装 4、每 32 ns 减 1，一次忙信号至少关借用 96–128 ns（与 pcb 相同）。

### 2.4 写：私有窗 + 两个本地借用条件

- 静态 4 笔写窗口在均匀写上 −26%，但单核写单 HA 需要约 40 笔在途，4 笔窗口让它慢到 4.2 倍；写池常开又让均匀写只剩 −16.5%、读写混合 +4.4%。
- dfw：每链路私有 32 拍；超出时借用必须同时满足
  - **`wq ≤ wbusy = 64`**：`wq` 是本核"已发写请求、数据还没被端口接收"的拍数。均匀写时每核都有大量写数据堵在自己端口，借用被挡住，窗口起作用；单核写单 HA 时端口不堵，可以借（机制解释，本仓库未单独计数验证；参数效果见 §13）。
  - **`Σ_L 写在途 + w ≤ wtot = 384`**：给借用封顶。
- 两个量都在 AIC / NI 内部，立刻可见，没有 RTT 滞后（已确认可在 NI 实现）。试过用 3DIO 的"欠写"计数经 Comp 的 CBusy 带回：Comp 要等数据过链路、HA 处理完才回来，滞后一个完整写 RTT，更差，还要多一组 3DIO 计数器（§13）。

### 2.5 L1.5 读：COC 打标记，AIC 按组记 1 bit

- COC 读不过 3DIO，3DIO 的 CBusy 不会因它变高；放进跨 3DIO 的读窗口，那个窗口按 3DIO 的时延积定，对 RTT 约 40 ns 的 COC 太大（不区分时 64 B L1.5 读 +1.2%，对 srcfc +1.9%，未过）。
- AIC 发射时不知道会不会命中，但**同一链路组上前一笔读是不是 L1.5 命中，COC 已经在 DAT 上告诉了它**。COC 在它从 L1.5 送出的每拍读 DAT 上写源编码 `kSrcCocL15 = 3`；AIC 每链路组 1 bit `mark[G]`，每收到一拍读 DAT 就置为"这拍是否带该编码"。新读按发射时所在组的标记进 L1.5 窗口或 3DIO 窗口。
- L1.5 窗口：每组 `lwin = 32` 拍，权重 `max(拍数, lfloor = 3)`（64 B 读每组最多约 11 笔，512 B 读 4 笔），每核共享池 `lpool = 36` 拍让局部热点组多借几笔。
- **标记复位为 3DIO**：不带 COC 编码的流量永远不会进 L1.5 窗口，L1.5 以外的行为与"没有 L1.5 窗口"逐位相同。代价是每组第一拍 COC 数据回来之前的读按 3DIO 窗口发（64 B 读时 P+S = 216 拍，等于不限）。复位为 L1.5 在纯 L1.5 用例上更好，但跨 3DIO 的 128 B 读写退步 0.1–1.2%（§13）。

### 2.6 每笔读记住自己进了哪个窗口

标记可能在一笔读在途时翻转。读完成时**必须**从发射时进的那个窗口退出，否则两个窗口的计数一个漂高、一个漂低，最终一个永远满、一个永远空。实现方式二选一（§7.8）：每个读跟踪项多存 1 bit（本文参考实现，面积按 512 项计），或两类读从不相交的 TxnID 段分配（⚠ 待确认分配器能否分段）。

### 2.7 前瞻 16 项

窗口按拍计且 P 只有 3 笔，HA→链路的分块映射会让队头连续十几笔落在同一条链路上；COC 也是分块映射。前瞻 4 项跳不出去（L1.5 窗口 16 拍时，前瞻 4 下 512 B L1.5 读 +147%，前瞻 16 下 +11%）。

### 2.8 稳定性直觉

- 读侧：负反馈环与 pcb 相同（借用多 → 欠拍上升 → 等级 ≥1 → 关借用 128 ns → 欠拍回落），有下限 P 兜底。
- 写侧：没有远端反馈，只有本地量；最坏状态是"每链路 32 拍、不借"，即静态窗口。
- L1.5：标记只决定新读进哪个窗口；两个窗口各自有下限（P、lwin），误分类的最坏后果是按另一个窗口的大小发，不会死锁。

---

## 3. 方案总览（架构）

```
请求方（每 core 一套 DfwCore + TxnTable；放在 AIC 或与其相连的 NI；core 的两个端口共享）
┌──────────────────────────────────────────────────────────────┐
│ 发射队列（前瞻 16 项）：取前 16 项中第一个"可发射"的项           │        3DIO 顶侧（每条链路一个 DioMonitor）
│                                                              │  读 REQ  ┌─────────────────────────────────┐
│ 读，G = 地址的链路组，kind = (lwin && mark[G]) ? L15 : DIO      │ ───────► │ E1: cnt = min(4095, cnt + 拍数)  │
│   DIO： rd[G]+w ≤ P  ||  (rd_pool + 新增超出 ≤ S && hold[G]==0)  │          │                                 │
│   L15： l15[G] < lwin || (lpool && l15_pool + lw ≤ lpool)       │  读 DAT  │ E2: dat.CBusy = level(cnt) ← 先  │
│ 写，L = 地址的链路：                                           │ ◄─────── │     cnt = max(0, cnt − 1)  ← 后  │
│   wr[L] < wwin || (wq ≤ wbusy && wsum + w ≤ wtot)               │ (CBusy)  └─────────────────────────────────┘
│                                                              │
│ 收读 DAT 每拍：mark[G] = (src == COC_L15)；                    │        同 die COC（每个端口，无新状态）
│               非 COC 拍的等级取同拍最大，拍末锁存，≥1 → hold=4   │  读 DAT  ┌─────────────────────────────────┐
│ 读最后一拍：按发射时记下的 kind 退出窗口                         │ ◄─────── │ C1: L1.5 命中送出的读 DAT 每拍： │
│ 写数据每拍被端口接收：wq −= 1；Comp：按拍退出写窗口              │ (src=3)  │     dat.cbusy_src = COC_L15      │
│ 每 48 拍 strobe：hold[G] = max(0, hold[G] − 1)                   │          └─────────────────────────────────┘
└──────────────────────────────────────────────────────────────┘
```

三个硬件块只通过读 DAT 上的 CBusy（2 bit）和 CBusy 源编码耦合；**禁止**请求方直接读取 3DIO 或 COC 内部的计数器或命中结果。写侧没有任何跨模块信号。

---

## 4. 微架构

### 4.1 3DIO 顶侧：DioMonitor（每条链路一个；与 pcb 相同）

| 字段 | 位宽 | 复位 | 说明 |
| --- | ---: | ---: | --- |
| `cnt` | 12 | 0 | 欠读数据拍数，饱和于 4095，不回绕、不借位 |
| 阈值 t1/t2/t3 | 9 bit 比较 | — | 单位 8 拍（= `cnt >> 3` 比较），默认 40/64/128；⚠ 必须可编程（§5.2 第 4 条） |

| 事件 | 时刻 | 动作 |
| --- | --- | --- |
| **E1** 读 REQ 下行 | REQ **确实**被链路接收的那一拍 | `cnt = min(cnt_max, cnt + beats)`，`beats` = 这笔读在**本监测点**将返回的 DAT 拍数（64 B 读 1，128 B 读 2，512 B 读 8） |
| **E2** 读 DAT 上行 | 一拍读 DAT **确实**被请求方一侧网络接收的那一拍 | ① `flit.CBusy = level(cnt)`；② `cnt = max(0, cnt − 1)` |

- **只计读。** 写 REQ、写 DAT、响应、snoop 都不碰 `cnt`。COC 的读不经过 3DIO，自然不计。
- **E1 必须在"确实下行"之后**；**E2 必须先算等级再减**（等级包含本拍自身）。
- **E2 被拒（flit 留在队头重试）时，不改 `cnt`，flit 的 CBusy 恢复原值**；重试时按当时的 `cnt` 重新算。重复递减会让 `cnt` 恒 0，表现为"打开开关读侧没有效果"。
- 同一拍内 E1 先于 E2 处理（最多早一拍，不影响结论）。
- 等级：`level = cnt ≥ 8·t3 ? 3 : cnt ≥ 8·t2 ? 2 : cnt ≥ 8·t1 ? 1 : 0`。阈值单位固定是 8 拍（512 B），与读粒度无关；`t1 = 40` 即欠 320 拍 = 20 KB。

### 4.2 COC：L1.5 命中源编码（每个端口，无新状态）

| 事件 | 时刻 | 动作 |
| --- | --- | --- |
| **C1** COC 送出读 DAT | COC 从 **L1.5 命中**送出的每一拍读 DAT | `flit.cbusy_src = kSrcCocL15`（= 3） |

- **每一拍都写**，不只第一拍或最后一拍：AIC 每拍都更新标记。
- **只对 L1.5 命中。** ⚠ 若 COC 也转发 miss（数据从 bottom die 经 COC 回来），转发的 DAT **禁止**带这个编码；否则跨 3DIO 的读会被当成 L1.5 读，窗口偏紧。
- 源编码字段：本仓库用已有的 `flit_cbusy_src`（已有取值 `CBUSY_SRC_NONE = 0`、`CBUSY_SRC_NOC_RB = 1`；pcb 的交接文档另建议 3DIO 用 `CBUSY_SRC_DIO = 2`）。⚠ 也可以用 CHI DAT 的 DataSource 一类字段；需确认 COC 能否写、顶层环上没有别的模块改写它（§7.6）。
- COC 读 DAT 的 CBusy 值不重要：请求方**不用** COC 拍的等级（§4.5 第 5 条）。本仓库 COC 送出的 CBusy 是 0。

### 4.3 请求方：DfwCore（每 core 一个；放在 AIC 或与其相连的 NI；core 的所有请求端口共享）

位宽 = 可达最大值的二进制位数（推导见表下）。

| 字段 | 位宽 | 数量 | 复位 | 说明 |
| --- | ---: | ---: | ---: | --- |
| `rd[L]` | 8 | ×8 链路 | 0 | 按 3DIO 窗口发的读在途拍数，≤ P + S = 216 |
| `rd_pool` | 8 | 1 | 0 | 读池占用 = Σ_L max(0, rd[L] − P)，≤ S = 192 |
| `hold[L]` | 3 | ×8 | 0 | 保持计数，装载值 4，0 = 可借 |
| `cb_lv[L]` | 2 | ×8 | 0 | 最近锁存的等级（仅 `hold = 0` 的配置用；定稿 hold = 4 时不参与判断） |
| `cb_new[L]` | 3（含"无"） | ×8 | 无 | 本拍收到的最大等级，拍末清为"无"（组合逻辑，不计面积） |
| `prescaler` | 6 | 1 | 0 | ÷`hold_div` 计数器 |
| `wr[L]` | 9 | ×8 | 0 | 写在途拍数；私有窗最多越到 39，借用时一条链路可到 384 |
| `wsum` | 10 | 1 | 0 | Σ_L wr[L]，≤ 384 + 7 × 39 = 657 |
| `wq` | 12 | 1 | 0 | 未被端口接收的写数据拍数，≤ 256 笔 × 8 = 2,048 |
| `mark[G]` | 1 | ×8 组 | 0（3DIO） | 该组最近一拍读 DAT 是否带 COC 命中编码 |
| `l15[G]` | 7 | ×8 | 0 | 按 L1.5 窗口发的读在途拍数（权重 max(拍数, 3)），≤ lwin + lpool = 68 |
| `l15_pool` | 7 | 1 | 0 | Σ_G max(0, l15[G] − lwin)，≤ 36 + 7 × 7 = 85 |
| 每笔读的 `kind` | 1 | ×512 读跟踪项 | — | 发射时进了哪个窗口（或用 TxnID 分段代替，§7.8） |
| 参数寄存器 | P/S 13，wwin 6，wtot 9，wbusy 7，lwin+lfloor 8，lpool 6 | 1 | 配置 | 只读 |

位宽推导：私有窗 / L1.5 窗 / 写窗只检查"发射前"的计数，所以放行的那一笔可以越过窗口最多 7 拍（一笔 512 B 是 8 拍）；借用检查的是池或总量。由此 L1.5 每组最多 `lwin + lpool`，L1.5 池最多 `lpool + 7 × 7`（其余 7 组各越界 7 拍且不经池检查），写总量最多 `wtot + 7 × (wwin + 7)`。3DIO 读的私有检查是 `rd + w ≤ P`（不越界），所以 `rd ≤ P + S`、`rd_pool ≤ S`。

**不变式（必须每拍成立）**：

```
rd_pool  == Σ_L max(0, rd[L]  − P)     且 rd_pool ≤ S
l15_pool == Σ_G max(0, l15[G] − lwin)  （可以超过 lpool，最多 85）
wsum     == Σ_L wr[L]
```

### 4.4 请求方逐拍时序（顺序是语义的一部分，必须照做）

每个请求方时钟拍（本仓库 AIC 1.5 GHz）按以下 5 步执行：

```
① BEGIN（拍首）
     若 prescaler % hold_div == hold_div − 1：对每条链路 hold[L] = max(0, hold[L] − 1)    （strobe）
     prescaler += 1
     —— 先递减再发射：hold 到期的那一拍就能借

①' 写数据出口（发射之前）
     本拍每有一拍写数据被本核端口接收：wq = max(0, wq − 1)

② ISSUE（发射；前瞻见 §4.7；同拍可发多笔，每发一笔立即更新计数，后面的判断看到新值）
     读，G = link_of(addr)，b = 拍数：
       kind = (lwin > 0 && mark[G]) ? L15 : DIO
       DIO：w = b
            can = rd[G] + w ≤ P  ||  (rd_pool + take ≤ S  &&  gate_open(G))
            take = max(0, rd[G] + w − P) − max(0, rd[G] − P)
            发出后：rd_pool += take；rd[G] += w
       L15：w = max(b, lfloor)
            can = l15[G] < lwin  ||  (lpool > 0  &&  l15_pool + w ≤ lpool)
            发出后：l15_pool += max(0, l15[G] + w − lwin) − max(0, l15[G] − lwin)；l15[G] += w
       发出后把 kind 存进这笔读的跟踪项
     写，L = link_of(addr)，w = b：
       can = wwin == 0  ||  wr[L] < wwin  ||  (!(wbusy > 0 && wq > wbusy)  &&  wtot > 0 && wsum + w ≤ wtot)
       发出后：wr[L] += w；wsum += w；wq += b（wq_at_dbid 时 wq 改在 DBID 到达时加，§7.3 第 8 条）
     gate_open(G) = (hold > 0) ? hold[G] == 0 : cb_lv[G] < gate
     拒绝：该请求原样留在队列，不消耗任何信用、不丢弃、不重新生成

③ RECEIVE（收数据与响应）
     写的 Comp：L、w = 发射时记录的值；wsum −= min(wr[L], w)；wr[L] = max(0, wr[L] − w)
     读 DAT 的每一拍（G、kind、b = 该读发射时记录的值）：
       coc = (dat.cbusy_src == COC_L15)
       若 !coc：cb_new[G] = max(cb_new[G], min(dat.CBusy, 3))
       mark[G] = coc                                        （每拍都更新；同拍多拍时按处理顺序，最后一拍为准）
       若这是该读的最后一拍：从 kind 对应的窗口退出
         DIO：rd_pool −= max(0, rd[G] − P) − max(0, rd[G] − w − P)；rd[G] −= w        （w = b）
         L15：l15_pool −= max(0, l15[G] − lwin) − max(0, l15[G] − w − lwin)；l15[G] −= w （w = max(b, lfloor)）

④ END（拍末锁存，寄存器语义）
     对每条本拍收到过非 COC 读 DAT 的链路 G（cb_new[G] ≠ 无）：
          cb_lv[G] = cb_new[G]
          若 cb_lv[G] ≥ gate 且 hold > 0：hold[G] = hold      （重装，不叠加）
          cb_new[G] = 无
     —— 本拍锁存的等级 / hold，下一拍的 ISSUE 才看得到
```

### 4.5 边界规则逐条（1–11 在 §10 单测或 §9.7 差分测试里有覆盖；12–14 是防御性规则）

| # | 规则 | 原因 / 错误后果 |
| --- | --- | --- |
| 1 | 3DIO 读私有检查用 `rd + w ≤ P`（发射后不越过 P）；L1.5 与写用 `n < win`（发射前低于窗口即放行，可越界最多 w−1） | 验证过的语义。"统一成一种"会改变 64 B / 512 B 混合时的行为，并改变位宽 |
| 2 | 3DIO 读借用按**新增超出量** `take` 检查池；L1.5 借用按**整笔权重** `w` 检查池；池计数都按超出量增减 | 同上，照抄。跨过 P 的那一笔只从池里拿超出 P 的部分 |
| 3 | 写借用的两个条件是"与"：`wq > wbusy` 时一律不借；`wq == wbusy` 仍可借 | 单测 `wq == wbusy still borrows` |
| 4 | 读退出窗口用**发射时**记下的 kind，不用当前标记 | 标记在途中翻转时，用当前标记会让两个池计数漂移（差分测试的变异体"按当前标记退出"被抓到） |
| 5 | COC 拍（`src == COC_L15`）**不参与**等级、不装 hold；但每一拍（含 COC 拍）都更新标记 | COC 的 CBusy 不代表 3DIO 拥塞。本仓库 COC 拍的 CBusy 恒 0，所以"喂 0"与"不喂"等价（hold > 0 时），但目标模型的 COC 可能写别的值 |
| 6 | 标记更新覆盖 512 B 读的每一拍，不只最后一拍 | 与本仓库仿真一致 |
| 7 | 同拍多拍读 DAT：等级取最大，hold 只装一次；标记以最后处理的那一拍为准 | 标记只在下一拍的 ISSUE 才用到 |
| 8 | 释放的名额本拍不可再用（ISSUE 在 RECEIVE 之前） | c 拍释放、c+1 拍可用 |
| 9 | 写数据出口（①'）在 ISSUE 之前 | 本拍被端口接收的写数据本拍就不算"堵" |
| 10 | hold 运行中再收到忙等级：重装为 4，不叠加；低于 gate 的等级不清 hold | 保证"至少关 96–128 ns" |
| 11 | 门关闭时已借出的读继续在途；只是不再借新的；私有 P 不受影响 | 门控不压到 P 以下 |
| 12 | `beats = 0` 的请求按 1 拍计 | 防御；正常不会出现 |
| 13 | 减法饱和于 0 只是防御，正常运行时不应触发 | 触发说明配对错了，看 §8 的残差计数 |
| 14 | 写 Comp 只对写有效；读的 TxnID 不会被当成写释放，反之亦然 | `TxnTable` 按 kind 区分 |

### 4.6 L1.5 标记与窗口

- `mark[G]` 在复位时为 0（3DIO）。运行中不再复位；只靠读 DAT 更新。
- `lwin = 0` 关闭 L1.5 类：所有读都按 3DIO 窗口发，标记照常更新但不起作用。
- 典型时间线（纯 L1.5 用例，闭环 t≈0 全部发出）：

```
t=0         所有组 mark = 0；每核按 3DIO 窗口发读：64 B 读 P+S = 216 拍，等于不限
t≈40 ns     每组第一拍 COC 数据回来：mark[G] = 1，该核该组翻转一次
之后        新读进 L1.5 窗口：每组 32 拍（64 B 读按 3 拍计，约 11 笔）+ 核内共享 36 拍
结束        每核每组恰好翻转一次；本仓库 64 B L1.5 读有 29–37% 的读在翻转之前发出（误分类），512 B 为 18–23%
```

- 不经过 COC 的用例里标记从不翻转（本仓库所有非 L1.5 格子 `mark_flips = 0`）。
- ⚠ 标记的前提是"同一链路组上相邻的读大多同为命中或同为不命中"。本仓库的用例要么全命中、要么全不经过 COC，这个前提最有利；混合用例没有数据（§14）。

### 4.7 前瞻（lookahead，16 项）

```
在发射队列的前 min(16, 队列长度) 项中，从队头开始找第一个"可发射"的项：
   - 读：can_issue_read(G, 拍数) 为真，且本核读在途未达上限（本仓库 512 笔）
   - 写：can_issue_write(L, 拍数) 为真，且本核写在途未达上限（本仓库 256 笔）
   - 其余请求：恒为可发射（仍受原有信用 / 流控约束）
找到则发射该项并从队列中移除，其余项相对顺序不变；找不到则该端口本拍不发。
```

- 本仓库参考实现中，一个 core 的两个端口共享一个按 core 配额预生成的目标序列（两个端口的生成器交替填入）；端口轮询（round-robin），每次选一个"前 16 项里有可发项、且有 REQ 信用"的端口，发它的第一个可发项；同拍反复进行，直到没有端口能发或某次发送失败。伪代码见 §7.5。
- 面积按"2 端口 × 16 项 × 7 bit HA 编号"计（§4.10）。目标模型若每端口一个队列，每端口前瞻 16 项；与共享队列的差别未测，在报告里写明。
- ⚠ 仿真**不建模同地址保序**。硬件上前瞻只允许跨不同地址重排；同地址（或同 cache line）的请求**必须**保持顺序。需确认 AIC 端口队列能否支持 16 项跳选、能否一拍内找到第一个可发项。
- 若目标模型的请求队列结构上不支持乱序取项：先按严格队头阻塞实现，在报告中写明"未实现前瞻"，不要自行发明队列结构。预期会明显变差（前瞻 4 时 L1.5 小窗口 +147%）。

### 4.8 跨时钟

3DIO 顶侧（本仓库 2.5 GHz）、COC、请求方（1.5 GHz）可以是不同时钟。等级和源编码随 flit 走，在请求方按请求方时钟处理与锁存，不需要握手或同步器模型。

### 4.9 一次 hotspot 读的时间线（便于自查；与 pcb 相同，只是单位换成拍）

```
t=0        多个核同时开始读同一组 HA（同一条链路 L）；每核在 L 上立即发到 P + S = 216 拍
t≈5–20ns   L 的 cnt 越过 8·t1 = 320 拍
t+返程     请求方收到带 level ≥ 1 的读 DAT；当拍 END 锁存，hold[L] = 4
下一拍     所有收到该拍的核停止在 L 上借用（私有 24 拍照常）
之后       hold 每 32 ns 减 1；只要链路仍欠 ≥ 320 拍，每拍返回的数据都会把 hold 重装回 4
```

### 4.10 面积（寄存器位代理，非综合面积）

口径：面积代理 = 1 + 新增状态位 / 10⁵；120 核；整片 96 条 3DIO 链路；位宽 = 最大值的二进制位数，比较器按被比较寄存器的位宽计；阈值常数、HA→链路表、前瞻挑选逻辑不计。

| 字段 | 位宽 | 数量 | 每核 bit |
| --- | ---: | ---: | ---: |
| 读：在途拍数 / 链路（≤ 216） | 8 | ×8 | 64 |
| 读：hold 计数（装 4） | 3 | ×8 | 24 |
| 读：P / S 寄存器 | 13 | ×1 | 13 |
| 读：在途 < P 比较 | 8 | ×8 | 64 |
| 读：池计数 + 池 < S 比较 | 16 | ×1 | 16 |
| 读：预分频 ÷48 | 6 | ×1 | 6 |
| 写：在途拍数 / 链路（≤ 384） | 9 | ×8 | 72 |
| 写：在途 < 32 比较 | 9 | ×8 | 72 |
| 写：窗口寄存器 | 6 | ×1 | 6 |
| 写：全链路总在途（≤ 657）+ wtot 寄存器 + 比较 | 29 | ×1 | 29 |
| 写：未发出拍数（≤ 2,048）+ wbusy 寄存器 + 比较 | 31 | ×1 | 31 |
| L1.5：COC 命中标记位 / 链路组 | 1 | ×8 | 8 |
| L1.5：每笔读进了哪个窗口（读跟踪项） | 1 | ×512 | 512 |
| L1.5：在途拍数 / 链路组（≤ 68） | 7 | ×8 | 56 |
| L1.5：在途 < lwin 比较 | 7 | ×8 | 56 |
| L1.5：lwin + lfloor 寄存器 | 8 | ×1 | 8 |
| L1.5：池计数（≤ 85）+ lpool 寄存器 + 比较 | 20 | ×1 | 20 |
| 前瞻队列 2 端口 × 16 项（HA 编号） | 7 | ×32 | 224 |
| **AIC（或 NI）合计** | | | **1,281** |
| 3DIO 欠拍计数（12 bit）+ 阈值比较 9 | 21 | ×96 链路 | 2,016（全片） |
| COC：在 L1.5 命中的读 DAT 上写源编码 | 0 | | 0 |

| 方案 | 每核 bit | 新增位（含 3DIO） | 面积代理 | 对现有 srcfc 硬件（扣掉 srcfc 5,520 位） |
| --- | ---: | ---: | ---: | ---: |
| srcfc（现有） | 46 | 5,520 | 1.0552 | 0 |
| srcfc_pcb | 228 | 29,376 | 1.2938 | +0.2386 |
| **srcfc_dfw v2，每笔读 1 bit（本文）** | **1,281** | **155,736** | **2.5574** | **+1.5022** |
| srcfc_dfw v2，TxnID 分段 | 769 | 94,296 | 1.9430 | +0.8878 |
| srcfc_dfw v2，TxnID 分段 + 前瞻 8 项（性能未全测） | 657 | 80,856 | 1.8086 | +0.7534 |

面积已确认可以接受，后续再优化。最大的一块是每笔读 1 bit（512 bit/核），TxnID 分段能整个省掉；其次是前瞻 16 项（224 bit/核）。

---

## 5. 参数

### 5.1 本仓库验证过的默认值

| 参数 | `Params` 字段 | 值 | 单位 | 含义 |
| --- | --- | ---: | --- | --- |
| P | `priv` | 24 | 拍 / (core, 链路) | 3DIO 读私有窗 |
| S | `pool` | 192 | 拍 / core | 3DIO 读共享池 |
| gate | `gate` | 1 | 等级 | 锁存等级 ≥ gate 即关借用 |
| hold | `hold` | 4 | strobe | hold 装载值；0 = 不用 hold，按锁存等级门控 |
| hold_div | `hold_div` | 48 | 请求方时钟拍 | 每 48 拍一个 strobe（1.5 GHz 下 32 ns） |
| t1/t2/t3 | `t1` `t2` `t3` | 40/64/128 | 8 拍 | 等级阈值（`cnt >> 3` 比较） |
| level_unit | `level_unit` | 8 | 拍 | 阈值单位；不要改 |
| cnt_max | `cnt_max` | 4095 | 拍 | 12 bit 饱和 |
| 写窗口 | `wwin` | 32 | 拍 / (core, 链路) | 写私有窗（4 笔 512 B）；0 = 写不受窗口限制 |
| wtot | `wtot` | 384 | 拍 / core | 借用时全核写总量上限；0 = 不借 |
| wbusy | `wbusy` | 64 | 拍 | 未被端口接收的写数据 > 64 时不借；0 = 不检查 |
| wq 起点 | `wq_at_dbid` | false | — | false = 写 REQ 发出即计入 `wq`（本仓库，不等 DBID）；true = DBID 到达才计入（§7.3 第 8 条，未验证） |
| lwin | `lwin` | 32 | 拍 / (core, 组) | L1.5 窗口；0 = 不分 L1.5 类 |
| lfloor | `lfloor` | 3 | 拍 | L1.5 读权重下限 |
| lpool | `lpool` | 36 | 拍 / core | L1.5 共享池；0 = 不借 |
| 标记复位值 | `mark_reset_l15` | false | — | false = 3DIO（验证过的） |
| lookahead | `lookahead` | 16 | 项 | 前瞻深度（由集成层使用） |
| 读写在途上限 | （原模型） | 512 / 256 | 笔 / core | 原有上限，不改 |
| 底座 | （原模型） | off | — | 不带 srcfc 的顶层环静态限速（已确认可以去掉）。目标若有等价限速，验证时关掉；保留它未验证 |

### 5.2 迁移到另一个 SoC 时怎么换算（按顺序做）

参数的物理含义以时间（ns）和字节量表达；换平台时按物理含义换算，不要照抄拍数。

1. **hold_div（必须换算）**：一个 strobe = 32 ns。`hold_div = round(32 ns × f_req_GHz)`（1.5 GHz → 48；2.0 → 64；2.5 → 80；1.0 → 32），`f_req` 是运行 DfwCore 的时钟。
2. **拍（必须确定）**：所有窗口都按请求方的 64 B 拍计。目标模型的拍宽若不是 64 B，**按字节换算所有窗口值**（例如 32 B 拍：P = 48、S = 384、wwin = 64、wtot = 768、wbusy = 128、lwin = 64、lfloor = 6、lpool = 72），阈值单位 `level_unit` 也随之 ×2。分别确定：
   - `B_mon`：一笔读在 3DIO 监测点返回的 DAT 拍数（E1 加的量，E2 每拍减 1）。
   - `B_req`：一笔读在请求方收到的 DAT 拍数（判断"最后一拍"，也是窗口权重）。
   - 写的 `b`：一笔写在请求方送出的数据拍数（`wq` 的增量，也是写窗口权重）。
   跨 die 时 flit 宽度可能变化（本仓库 bottom die 128 B/flit、top die 64 B/flit），各自必须等于该点实际流过的拍数。优先从请求 flit 的长度字段取（CHI `Size`；本仓库 `flit_paid`）。
3. **P、S（RTT 明显不同时重调）**：P 是"多核争一条链路时每核停住的量"，本仓库 3 笔 512 B；S 提供单核的带宽时延积：`W_min = 链路带宽 × 空载读 RTT ÷ 64 B`（本仓库 125–255 拍），`P + S = 216` 拍。S 在本仓库只扫过 96 / 192（96 时 HBM 读最差种子 +13.6%）；RTT 明显更长时按比例放大 S 是推测，未验证。
4. **t1/t2/t3（必须可编程，按实际 HBM 延迟定）**：HBM 延迟从 100 ns 涨到 200 ns（RTT 约 204 → 304 ns）时，定稿阈值让 HBM 读 +3.5%；×2（80/128/256）恢复到 −0.3%。按 `t ∝ 跨 3DIO 读的典型 RTT` 缩放后取整；检查 `8 × t3 ≤ cnt_max`，否则加宽 `cnt`。
5. **wwin、wtot、wbusy**：`wtot` 要覆盖单核写单 HA 的带宽时延积（本仓库约 40 笔 512 B = 320 拍；256 时 F2w 慢 9.6%，384 只慢 1%）。`wwin` 在本仓库扫过 2/4/8 笔（4 笔最好）。`wbusy` 16–128 差别不大。这些在其他平台上的取值没有物理推导，按本仓库值起步，在目标上做小范围扫描。
6. **lwin、lfloor、lpool**：纯经验值（§13），与 COC 的 RTT（约 40 ns）、COC 的 512 B 分块交织强相关；64 B 读每组笔数不单调（lfloor 4 → +41%，lfloor 1 → +1.2%）。目标上**必须**重扫，起点用本仓库值。
7. **lookahead**：≥ 地址分块映射中连续落在同一链路 / 同一 COC 组的请求数 + 4（本仓库 12 + 4 = 16）。
8. **gate、hold**：不改（1 / 4）。

位宽随参数重算（§4.3 表下的公式）。

---

## 6. 参考实现（C++17，不依赖任何仿真器，直接复制）

保存为目标仓库中的一个新头文件，例如 `srcfc_dfw.h`。只允许改 namespace。
语义与本仓库仿真器（`TrafficGen.h` 的 `tgt_ok` / `link_ok` / `local_ok` / `release_link` / `complete` 里的标记更新，`LinkBusyWindow.h` 的 `PcbCore` / `L15Mark` / `DioMonitor`）逐条相同，由差分测试核对（§9.7）。区别仅为：① 所有计数（含在途拍数、池、写总量、`wq`）都在 `DfwCore` 内部，调用方只报事件；② 预分频在 `DfwCore` 内部；③ 增加事务表 `TxnTable`，存每笔的链路、窗口类别与拍数；④ COC 拍不喂等级（本仓库 COC 拍 CBusy 为 0，等价）；⑤ 多一个仿真里没有的移植选项 `wq_at_dbid`（默认关，§7.3 第 8 条），关闭时行为不变。

```cpp
#pragma once
// srcfc_dfw (v2): source-side flow control for data-flow workloads over shared die-to-die links.
//   DioMonitor : one per 3DIO link, at the requester (top-die) end. Owed read beats -> 2-bit level
//                stamped on every read DAT beat's CBusy (same block as srcfc_pcb).
//   DfwCore    : one per requester core (in the AIC or its NI). Every count is in 64 B beats.
//                3DIO reads : private window P per link + shared pool S per core; borrowing above P
//                             only while the link's hold counter is 0 (srcfc_pcb, counted in beats).
//                writes     : private window per link; above it a write may borrow only while the core's
//                             unsent write-data beats <= wbusy and its writes on all links <= wtot.
//                L1.5 reads : window lwin per link group + shared pool lpool per core; a read weighs
//                             max(beats, lfloor). A read is an L1.5 read when the last read DAT on its
//                             group carried the COC's L1.5-hit source code (one mark bit per group).
//   TxnTable   : requester side, txn id -> (link, class, weight, DAT beats still expected).
// No simulator dependency.
#include <algorithm>
#include <array>
#include <cstdint>
#include <unordered_map>

namespace srcfc_dfw {

// Source code the COC writes on every read DAT beat it serves from L1.5 (CBusy-source field).
inline constexpr uint32_t kSrcCocL15 = 3;

struct Params {
    bool enabled = false;        // master switch; false => integration hooks must do nothing
    // 3DIO reads (beats)
    uint32_t priv = 24;          // P: private read beats per (core, link)
    uint32_t pool = 192;         // S: shared borrow beats per core
    uint32_t gate = 1;           // borrowing blocked once a latched level >= gate
    uint32_t hold = 4;           // a busy beat loads hold[L] = hold; 0 => gate on the latched level
    uint32_t hold_div = 48;      // strobe period in requester cycles (= round(32 ns * f_GHz))
    // link monitor
    uint32_t t1 = 40;            // level thresholds in units of level_unit owed beats
    uint32_t t2 = 64;
    uint32_t t3 = 128;
    uint32_t level_unit = 8;     // 8 => the level is (cnt >> 3) compared with t1/t2/t3
    uint32_t cnt_max = 4095;     // saturating owed-beat counter (12 bit)
    // writes (beats)
    uint32_t wwin = 32;          // private write beats per (core, link); 0 => writes unwindowed
    uint32_t wtot = 384;         // a borrow keeps the core's write beats on all links <= wtot; 0 => no borrow
    uint32_t wbusy = 64;         // no borrow while unsent write-data beats > wbusy; 0 => no such test
    bool wq_at_dbid = false;     // true: a write's beats count as unsent from its DBID, not from its REQ
    // L1.5 reads (beats)
    uint32_t lwin = 32;          // window per link group; 0 => no L1.5 class, every read is a 3DIO read
    uint32_t lfloor = 3;         // an L1.5 read weighs max(beats, lfloor)
    uint32_t lpool = 36;         // shared beats above lwin per core; 0 => no borrow
    bool mark_reset_l15 = false; // reset value of the group marks; false ("3DIO") is the validated one
    uint32_t lookahead = 16;     // issue-queue lookahead depth (used by the integration, not here)
};

inline uint32_t level_of(const Params& p, uint32_t owed_beats) {
    const uint64_t u = p.level_unit ? p.level_unit : 1;
    const uint64_t o = owed_beats;
    if (o >= uint64_t(p.t3) * u) return 3;
    if (o >= uint64_t(p.t2) * u) return 2;
    if (o >= uint64_t(p.t1) * u) return 1;
    return 0;
}

// ---------------------------------------------------------------- link side
class DioMonitor {
   public:
    void reset() { cnt_ = 0; }
    // E1: a read REQ that will return `beats` DAT beats was accepted down the link.
    void on_read_req(const Params& p, uint32_t beats) {
        const uint64_t n = uint64_t(cnt_) + beats;
        cnt_ = static_cast<uint32_t>(std::min<uint64_t>(p.cnt_max, n));
    }
    // E2 step 1: level for the read DAT beat leaving towards the requester (before the decrement).
    uint32_t level(const Params& p) const { return level_of(p, cnt_); }
    // E2 step 2: that beat was accepted by the requester-side network. Call ONLY on acceptance.
    void on_read_dat() {
        if (cnt_) --cnt_;
    }
    uint32_t owed_beats() const { return cnt_; }

   private:
    uint32_t cnt_ = 0;
};

// ---------------------------------------------------------------- requester side
enum class Kind : uint8_t { DioRead = 0, L15Read = 1, Write = 2 };

struct Latch {
    uint32_t loads = 0;  // links whose hold was (re)loaded this cycle
    bool busy = false;   // some link latched level >= gate this cycle
};

template <uint32_t kLinks = 8>
class DfwCore {
   public:
    DfwCore() { cb_new_.fill(-1); }
    void reset(const Params& p) {
        *this = DfwCore();
        p_ = p;
        mark_.fill(p.mark_reset_l15);
    }
    const Params& params() const { return p_; }

    // ① BEGIN of a requester cycle (before any issue). Returns true if the strobe fired.
    bool begin_cycle() {
        const bool fire = p_.hold && p_.hold_div && (prescaler_ % p_.hold_div == p_.hold_div - 1);
        if (fire)
            for (auto& h : hold_)
                if (h) --h;
        ++prescaler_;
        return fire;
    }

    // Window a new read on `link` goes to, decided by the group's mark at issue time.
    Kind read_kind(uint32_t link) const { return (p_.lwin && mark_[link]) ? Kind::L15Read : Kind::DioRead; }
    // Beats a txn of `kind` with `beats` DAT beats holds in its window.
    uint32_t weight(Kind kind, uint32_t beats) const {
        const uint32_t b = std::max<uint32_t>(1, beats);
        return kind == Kind::L15Read ? std::max(b, p_.lfloor) : b;
    }
    bool gate_open(uint32_t link) const { return p_.hold ? hold_[link] == 0 : cb_lv_[link] < p_.gate; }

    // ② admission test for one read to `link` returning `beats` DAT beats. No side effect.
    bool can_issue_read(uint32_t link, uint32_t beats) const {
        const Kind k = read_kind(link);
        const uint32_t w = weight(k, beats);
        if (k == Kind::L15Read) {
            const uint32_t n = l15_[link];
            return n < p_.lwin || (p_.lpool && l15_pool_ + w <= p_.lpool);
        }
        const uint32_t n = rd_[link];
        const uint32_t take = excess(n + w, p_.priv) - excess(n, p_.priv);
        return n + w <= p_.priv || (rd_pool_ + take <= p_.pool && gate_open(link));
    }
    // ② the read really left the requester. Returns the window it entered; store it with the txn.
    Kind on_issue_read(uint32_t link, uint32_t beats) {
        const Kind k = read_kind(link);
        const uint32_t w = weight(k, beats);
        if (k == Kind::L15Read) {
            l15_pool_ += excess(l15_[link] + w, p_.lwin) - excess(l15_[link], p_.lwin);
            l15_[link] += w;
        } else {
            rd_pool_ += excess(rd_[link] + w, p_.priv) - excess(rd_[link], p_.priv);
            rd_[link] += w;
        }
        return k;
    }
    // ③ one read DAT beat of a read on `link`, carrying CBusy `level` and CBusy-source `src`.
    // Every beat refreshes the group mark; only beats not served by the COC feed the 3DIO gate.
    // Returns true if the group mark flipped.
    bool on_read_beat(uint32_t link, uint32_t level, uint32_t src) {
        const bool coc = src == kSrcCocL15;
        if (!coc) {
            const int8_t lv = static_cast<int8_t>(std::min<uint32_t>(level, 3));
            if (lv > cb_new_[link]) cb_new_[link] = lv;
        }
        if (mark_[link] == coc) return false;
        mark_[link] = coc;
        return true;
    }
    // ③ last DAT beat of a read: leave the window recorded at issue (the mark may have flipped since).
    void on_read_done(uint32_t link, Kind kind, uint32_t beats) {
        const uint32_t w = weight(kind, beats);
        if (kind == Kind::L15Read) {
            l15_pool_ -= std::min(l15_pool_, excess(l15_[link], p_.lwin) - excess(sub(l15_[link], w), p_.lwin));
            l15_[link] = sub(l15_[link], w);
        } else {
            rd_pool_ -= std::min(rd_pool_, excess(rd_[link], p_.priv) - excess(sub(rd_[link], w), p_.priv));
            rd_[link] = sub(rd_[link], w);
        }
    }

    // ② admission test for one write to `link` carrying `beats` data beats. No side effect.
    bool can_issue_write(uint32_t link, uint32_t beats) const {
        if (!p_.wwin || wr_[link] < p_.wwin) return true;
        if (p_.wbusy && wq_ > p_.wbusy) return false;
        return p_.wtot && wsum_ + weight(Kind::Write, beats) <= p_.wtot;
    }
    // ② the write REQ really left; unless wq_at_dbid, its `beats` data beats are now waiting to be sent.
    void on_issue_write(uint32_t link, uint32_t beats) {
        const uint32_t w = weight(Kind::Write, beats);
        wr_[link] += w;
        wsum_ += w;
        if (!p_.wq_at_dbid) wq_ += beats;
    }
    // The write's DBID arrived (targets whose write data waits for it); its data may now be sent.
    void on_write_dbid(uint32_t beats) {
        if (p_.wq_at_dbid) wq_ += beats;
    }
    // One write-data beat of this core was accepted by its port.
    void on_write_beat_sent() {
        if (wq_) --wq_;
    }
    // The write's completion response (Comp / CompDBIDResp) arrived.
    void on_write_done(uint32_t link, uint32_t beats) {
        const uint32_t w = weight(Kind::Write, beats);
        wsum_ = sub(wsum_, std::min(wr_[link], w));
        wr_[link] = sub(wr_[link], w);
    }

    // ④ END of the requester cycle: registered latch of this cycle's levels.
    Latch end_cycle() {
        Latch r;
        for (uint32_t l = 0; l < kLinks; ++l) {
            if (cb_new_[l] < 0) continue;
            cb_lv_[l] = static_cast<uint8_t>(cb_new_[l]);
            if (cb_lv_[l] >= p_.gate) {
                r.busy = true;
                if (p_.hold) {
                    hold_[l] = static_cast<uint8_t>(std::min<uint32_t>(p_.hold, 255));
                    ++r.loads;
                }
            }
            cb_new_[l] = -1;
        }
        return r;
    }

    // Invariants: each pool counter equals the sum of its windows' excess; wsum is the write sum.
    bool invariant_ok() const {
        uint32_t rp = 0, lp = 0, ws = 0;
        for (uint32_t l = 0; l < kLinks; ++l) {
            rp += excess(rd_[l], p_.priv);
            lp += excess(l15_[l], p_.lwin);
            ws += wr_[l];
        }
        return rp == rd_pool_ && rd_pool_ <= p_.pool && lp == l15_pool_ && ws == wsum_;
    }

    uint32_t rd_inflight(uint32_t link) const { return rd_[link]; }
    uint32_t rd_pool_used() const { return rd_pool_; }
    uint32_t l15_inflight(uint32_t link) const { return l15_[link]; }
    uint32_t l15_pool_used() const { return l15_pool_; }
    uint32_t wr_inflight(uint32_t link) const { return wr_[link]; }
    uint32_t wr_total() const { return wsum_; }
    uint32_t wr_unsent() const { return wq_; }
    bool mark(uint32_t link) const { return mark_[link]; }
    uint32_t level(uint32_t link) const { return cb_lv_[link]; }
    uint32_t hold(uint32_t link) const { return hold_[link]; }

   private:
    static uint32_t excess(uint32_t n, uint32_t win) { return n > win ? n - win : 0; }
    static uint32_t sub(uint32_t a, uint32_t b) { return a > b ? a - b : 0; }

    Params p_{};
    uint64_t prescaler_ = 0;
    uint32_t rd_pool_ = 0, l15_pool_ = 0, wsum_ = 0, wq_ = 0;
    std::array<uint32_t, kLinks> rd_{}, l15_{}, wr_{};
    std::array<bool, kLinks> mark_{};
    std::array<uint8_t, kLinks> cb_lv_{}, hold_{};
    std::array<int8_t, kLinks> cb_new_{};  // -1 = no beat this cycle
};

// Requester side: per outstanding txn, its link, the window it entered and the DAT beats still expected.
class TxnTable {
   public:
    struct Entry {
        uint32_t link = 0;
        Kind kind = Kind::DioRead;
        uint32_t beats = 0;  // beats the txn was issued with (its window weight derives from this)
        uint32_t left = 0;   // read DAT beats still expected
    };
    struct Beat {
        bool tracked = false;  // false: not a dfw read (unknown id, write, untracked op)
        bool last = false;     // this beat completes the read
        Entry e{};
    };
    void clear() { m_.clear(); }
    void add(uint64_t txn_id, uint32_t link, Kind kind, uint32_t beats) {
        m_[txn_id] = {link, kind, beats, beats ? beats : 1};
    }
    Beat on_read_beat(uint64_t txn_id) {
        Beat b;
        auto it = m_.find(txn_id);
        if (it == m_.end() || it->second.kind == Kind::Write) return b;
        b.tracked = true;
        if (it->second.left) --it->second.left;
        b.e = it->second;
        if (it->second.left == 0) {
            b.last = true;
            m_.erase(it);
        }
        return b;
    }
    // Write completion response. Returns false for an unknown id or a read.
    bool on_write_comp(uint64_t txn_id, Entry& out) {
        auto it = m_.find(txn_id);
        if (it == m_.end() || it->second.kind != Kind::Write) return false;
        out = it->second;
        m_.erase(it);
        return true;
    }
    size_t size() const { return m_.size(); }

   private:
    std::unordered_map<uint64_t, Entry> m_;
};

}  // namespace srcfc_dfw
```

API 与 §4.4 步骤的对应：

| 步骤 | 调用 |
| --- | --- |
| ① BEGIN | `begin_cycle()` |
| ①' 写数据出口 | 每被端口接收一拍写数据：`on_write_beat_sent()`；`wq_at_dbid` 时 DBID 到达：`on_write_dbid(b)` |
| ② ISSUE | 读：`can_issue_read(G, b)` → 发出成功后 `kind = on_issue_read(G, b)`、`txn.add(id, G, kind, b)`；写：`can_issue_write(L, b)` → `on_issue_write(L, b)`、`txn.add(id, L, Kind::Write, b)` |
| ③ RECEIVE | 读 DAT：`bt = txn.on_read_beat(id)`；若 `bt.tracked`：`on_read_beat(bt.e.link, lv, src)`；若 `bt.last`：`on_read_done(bt.e.link, bt.e.kind, bt.e.beats)`。写 Comp：`txn.on_write_comp(id, e)` 为真则 `on_write_done(e.link, e.beats)` |
| ④ END | `end_cycle()` |
| 3DIO E1 / E2 | `DioMonitor::on_read_req(p, B_mon)` / `level(p)` 然后 `on_read_dat()` |

---

## 7. 集成到目标 CA 模型

### 7.1 先回答这 14 个问题（写进 `PORT_LOG.md` 开头；任一答不出就停下报告）

| # | 问题 | 怎么找 | 本仓库的答案（只作参照） |
| --- | --- | --- | --- |
| Q1 | 读写请求从请求方发出、"决定发不发"的代码在哪？ | 搜请求方端口 / NI 的发射函数、信用检查、`try_send`、`inject` | 流量发生器 `TrafficGen::issue()` |
| Q2 | 请求在请求方被拒时，能否原样留在队列、下拍重试，且不消耗信用？ | 读发射函数的拒绝 / 重试路径 | 能；被拒的目标留在前瞻队列 |
| Q3 | 发射队列能否从前 16 项里乱序取项？同地址保序由谁保证？ | 队列数据结构、保序逻辑 | 能（`std::deque` 前 16 项）；仿真不建模同地址保序 |
| Q4 | 3DIO 链路在模型里是哪个对象？一个对象管几条链路？ | 搜 D2D / die / link / bridge / mux | `Mux3dio` 管多条 `Link` |
| Q5 | 读 REQ "确实"进入链路下行的那一点？ | 链路对象的入队 / 发送函数 | `Mux3dio` 的 REQ 下行 `try_push` 成功后 |
| Q6 | 读 DAT 从链路上行、"确实"被请求方一侧网络接收的那一点？被拒时怎么重试？ | 链路对象的出队 / 投递函数 | `Mux3dio::pop_dat_up_lbw`，`try_send_dat` 成功才减；失败时恢复 CBusy、`push_front` |
| Q7 | COC 从 L1.5 命中送出读 DAT 的那一点？COC 是否也转发 miss？命中与转发怎么区分？ | COC / cache slice 的读响应路径 | `Endpoint` COC 角色送 DAT 处（`coc_mark && l15_on()`）；COC 只服务命中，不转发 |
| Q8 | DAT flit 上的 CBusy 与源编码字段叫什么？3DIO 顶侧 / COC → 请求方这一段谁还会写它们？ | 全仓 grep `cbusy`、`cbusy_src`、DataSource 的所有写入点 | `flit_cbusy`、`flit_cbusy_src`；该段无其他写入者 |
| Q9 | 地址 → 链路组 G 怎么算？请求方、3DIO、COC 用的是同一套编号吗？L1.5 命中时服务这笔读的 COC 端口与它不命中时走的链路是否同组？ | 地址映射 / 路由表 / HA→port、COC→port 映射 | HA→链路分块映射；COC 端口 `0x40+2G` / `0x41+2G` 与链路 G 同组 |
| Q10 | 请求的长度 / 拍数从哪里取？3DIO 监测点与请求方的 DAT 拍宽各是多少？ | 请求 flit 的 size 字段；两侧 flit 宽度 | `flit_paid`；top die 64 B/拍 |
| Q11 | 写数据什么时候可以送端口（是否要等 DBID）？"一拍写数据被端口接收"的那一点在哪？ | 写数据发送函数 | 底座 off 不等 DBID：写 REQ 发出后数据即可送；`flush_write_data` 里 `try_send_dat` 成功 |
| Q12 | 写的哪个响应表示"完成方已收齐写数据"？有没有在数据之前就回的合并响应（CompDBIDResp）？ | 完成方的写响应路径；请求方的响应处理 | HA 收齐写数据后发 Comp（`Endpoint.h` `enqueue_write_comp`）；DBID 响应另有 opcode，不当完成 |
| Q13 | "core" 是显式对象吗？一个 core 几个请求端口？请求方时钟频率？ | 拓扑 / 实例化代码 | 有 core（2 端口共享）；1.5 GHz |
| Q14 | 读跟踪项能否多存 1 bit？或 TxnID 分配器能否给两类读分不相交的段、各要多少项？ | 请求方的 txn 表 / ID 分配器 | 仿真的 txn id 无上限，存在 txn 上（`local_counted`） |

### 7.2 状态挂在哪

- **DioMonitor**：每条 3DIO 链路一个，挂在链路对象上，只在**请求方一端**计数（对称 chiplet 时每端一个，各自只计本端请求方发出的读）。
- **COC**：不加状态，只在 C1 落点写源编码。
- **DfwCore + TxnTable**：
  - 首选**每 core 一个**，该 core 的所有请求端口共享（这是验证过的配置）。放在 AIC 还是 NI 都可以（已确认），但同一个 core 的读窗口、写窗口、L1.5 窗口、`wq`、标记必须在同一个对象里。
  - 若模型没有 core 对象：每端口一个，**所有拍数参数**（P、S、wwin、wtot、wbusy、lwin、lpool）按端口数平分；⚠ 未验证，报告里写明。
  - **禁止**用跨实例的静态全局变量做共享。共享对象由拥有这些端口的父对象持有，生命周期与它一致。
- **Params**：构造时读一次，之后只读；`DfwCore::reset(params)` 装入。

### 7.3 钩子（目标模型中的落点用 Q1–Q14 的答案替换）

```
3DIO 顶侧（每条链路，链路时钟）
  E1  读 REQ 确实下行：          if (en && is_read(req)) dio[L].on_read_req(P, beats_mon(req));
  E2  读 DAT 一拍确实被上行接收： if (en && is_read_dat(dat)) { dat.cbusy = dio[L].level(P); dio[L].on_read_dat(); }
      E2 被拒（重试）：           恢复 dat 的原 CBusy，不调用 on_read_dat

COC（每个端口）
  C1  L1.5 命中送出的每拍读 DAT： if (en && served_from_l15(dat)) dat.cbusy_src = srcfc_dfw::kSrcCocL15;

请求方（每 core，请求方时钟；每拍严格按 R1 → W0 → W1 → R2 → R3 → R4）
  R1  拍首：                     if (en) core.begin_cycle();
  W0  写的 DBID 到达（仅 wq_at_dbid）：if (en) core.on_write_dbid(b);        // 见约束 8
  W1  每拍写数据被端口接收：      if (en) core.on_write_beat_sent();
  R2  发射（含前瞻，§7.5）：
        if (!en || 不是读也不是写)                                 → 原逻辑，不变
        读：G = group_of(addr); b = beats_req(req)
            if (!core.can_issue_read(G, b))                        → 本项不发，试前瞻下一项
            原逻辑发出；确实成功后：k = core.on_issue_read(G, b); txn.add(req.id, G, k, b);
        写：L = link_of(addr); b = beats_wr(req)
            if (!core.can_issue_write(L, b))                       → 本项不发，试前瞻下一项
            原逻辑发出；确实成功后：core.on_issue_write(L, b); txn.add(req.id, L, Kind::Write, b);
  R3  每拍收到的读 DAT：
        bt = txn.on_read_beat(dat.txn_id);                         // 未跟踪的 bt.tracked = false，跳过
        if (bt.tracked) {
            lv = 等级来源检查(dat)（§7.6）;
            if (core.on_read_beat(bt.e.link, lv, dat.cbusy_src)) ++mark_flips;
            if (bt.last) core.on_read_done(bt.e.link, bt.e.kind, bt.e.beats);
        }
      收到写的完成响应（Q12 的那个，不是 DBID）：
        if (txn.on_write_comp(rsp.txn_id, e)) core.on_write_done(e.link, e.beats);
  R4  拍末：                     if (en) { latch = core.end_cycle(); 诊断（§8）; }
```

关键实现约束：

1. **R2 的拒绝必须发生在任何副作用之前**：不消耗信用、不出队、不生成新请求、不改仲裁指针。在信用已扣减之后再拒绝，会导致信用泄漏、慢性死锁。
2. **`on_issue_*` 与 `txn.add` 必须在请求确实发出之后。** 原逻辑在准入之后还可能因信用不足失败，失败时什么都不调用。
3. **单槽缓冲的陷阱**：若请求方端口用"单槽"暂存请求，被拒的请求占着槽时，**必须**阻止下一拍读入新请求覆盖它。
4. **E1/E2 的方向**：E1 是"请求从请求方一侧进入链路"，E2 是"数据从链路交给请求方一侧"。写反的症状：`cnt` 单调增长或恒 0。
5. **E2 只对读数据**：上行通道若也承载其他 DAT，按 opcode 过滤。
6. **R1、W1、R4 必须每个请求方时钟拍都执行**（W1 没有写数据时就是不调用）。模型若对空闲拍做跳跃，要么禁用跳跃，要么恢复时补调 `begin_cycle()`。漏调 R1 → hold 不减 → 读借用永久关闭。
7. **W1 计的是"被本核端口接收"**，不是"进入写数据队列"，也不是"完成方收到"。`wq` 的含义是"已经可以发、但本核端口还没接收的写数据"。
8. **DBID 与 `wq`（⚠ 本仓库未建模）**：本仓库底座不等 DBID，写数据在 REQ 发出后即可送，所以参考实现在 `on_issue_write` 里 `wq += b`。目标若要等 DBID，照这样加会把等 DBID 的整段 RTT 计进 `wq`：单核写单 HA 时 `wq` 长期 > 64，借用被挡，退化成静态窗口（F2w 慢到约 4 倍）。此时**必须**置 `Params::wq_at_dbid = true`，并在每笔写的 DBID 到达时调用 `core.on_write_dbid(b)`；`wr[L]`、`wsum` 仍在 REQ 发出时加。这个选项在本仓库仿真里没有对应（单测覆盖了它的计数语义，性能未验证），报告里写明。
9. **写在哪一刻退出窗口（⚠）**：本仓库是完成方收齐写数据之后发出的 Comp，窗口因此覆盖了写数据过 3DIO 的时间。若目标在数据之前就回合并的 CompDBIDResp，**禁止**在它到达时退出窗口（窗口就只覆盖 REQ，不再限制写数据）；按 Q12 找"收齐数据后"的响应，找不到就停下报告。
10. **R3 的退出必须在最后一拍**：最后一拍由 `TxnTable` 按 `B_req` 判定。若目标已有"读完成"事件且确定在最后一拍，可在那里调 `on_read_done`，但 `on_read_beat` 仍需每拍调用。
11. **G 的来源**：请求方用地址查表得到 G，与 3DIO 侧对链路的编号必须一致；读最后从 COC 还是从 3DIO 回来都用发射时的 G（存在 `TxnTable` 里），**禁止**按回来的端口重算。

### 7.4 关闭时的形态

`enabled == false` 时：E1、E2、C1 不写任何字段；R1–R4 不调用；前瞻关闭（严格队头顺序，与改动前完全相同）；`TxnTable` 不加项。§9.3 逐位比较。

### 7.5 前瞻的集成伪代码（与本仓库仿真一致）

```
// 每个请求方时钟拍，在 R2 中执行；q = 本 core 的共享发射队列（或每端口一个，见 §4.7）
admissible(e) = !op_full(op(e)) &&
                (is_read(e)  ? core.can_issue_read(group_of(e), beats(e)) :
                 is_write(e) ? core.can_issue_write(link_of(e), beats(e)) : true)
blocked_ports = {}
loop:
    pick = -1; credit_miss = false
    for k in 0, 1:
        i = (rr + k) & 1
        if 端口 i 本核配额已发完 or i ∈ blocked_ports: continue
        if 前 min(lookahead, q.size()) 项中没有 admissible 的项: blocked_ports += i; continue
        if !port[i].has_req_credit(): credit_miss = true; continue
        pick = i; break
    if pick < 0: break                                   // 本拍结束
    rr = (pick + 1) & 1
    e = 前 min(lookahead, q.size()) 项中第一个 admissible 的项
    if !port[pick].try_send(req(e)): rr = pick; break    // 项留在队列，原位不动
    q.erase(e)；on_issue_*；txn.add(...)                  // 同拍可继续发，后面的判断看到更新后的计数
```

- 同拍发出多个请求时，每发一个都要调用 `on_issue_*`，后续的 `can_issue_*` 看到更新后的计数（参考实现的行为）。
- `op_full` 是原有的每核读写在途上限（本仓库读 512 笔、写 256 笔）。

### 7.6 CBusy 与源编码通路的检查（必做）

1. 全仓搜所有写 CBusy、CBusy 源编码字段的位置，逐个判断是否位于"3DIO 顶侧 → 请求方"或"COC → 请求方"这两段上。
2. **等级来源**：§6 的 `on_read_beat(link, level, src)` 对所有非 COC 拍都取等级。若 3DIO 顶侧到请求方这一段有别的写入者且无法关闭：让 E2 同时写源编码 `DIO = 2`，R3 里 `lv = (src == DIO) ? dat.cbusy : 0`；没有源编码字段时，在 DAT flit 中新增 2 bit `dfw_level` 字段代替 CBusy。
3. **COC 编码**：源编码字段上若已有别的取值，`kSrcCocL15` 必须与它们都不同；3DIO 和 HA **禁止**写这个值。不经过 COC 的用例里跑一次，`mark_flips` 必须是 0（§9.4）。
4. 若 DAT 在中途被拆分 / 合并（宽度转换）：等级取最大；源编码在拆分时每个子拍复制，合并时只要有一拍不是 COC 就当作非 COC。
5. 关闭开关时 E2、C1 不写任何字段。

### 7.7 只作用于哪些请求

| 请求 | 是否经过 dfw |
| --- | --- |
| 返回数据的读（ReadNoSnp / ReadOnce / ReadShared 等），不论最后从 COC 还是从 3DIO 回来 | **是**（AIC 发射时分不出来） |
| 写（WriteNoSnp / WriteUnique 等）及其数据 | **是** |
| 无数据返回的请求（CMO、Dataless）、snoop、DVM | 否 |
| 原子操作 | 默认否；如需纳入，读写两侧的钩子必须同时纳入 |
| ⚠ L1.5 写（本仓库没有建模） | 按写处理（进写窗口）；行为未验证 |

### 7.8 每笔读的窗口类别：两种实现

| 方式 | 做法 | 面积 | 状态 |
| --- | --- | ---: | --- |
| A：读跟踪项存 1 bit | `TxnTable::Entry::kind`（本文参考实现） | 512 bit/核 | 与仿真逐拍相同 |
| B：TxnID 分段 | 按发射时的 kind 从两个不相交的 TxnID 段分配；完成时由 TxnID 判断 kind | 0 | ⚠ 待确认分配器能否分段、两段各要多少项；段用完时该类读视为"不可发射"（留在队列），这在仿真里没有出现过 |

选 B 时，`TxnTable` 仍需要链路和剩余拍数（目标模型的读跟踪项里通常已有），只是 `kind` 改由 TxnID 算出；`on_read_done` 的调用不变。

---

## 8. 可观测项（必须实现）

每个 DioMonitor、COC 端口与 DfwCore 在仿真结束时打印一行（关闭开关时**一行都不打印**）：

```
[srcfc_dfw] <实例名> role=Dio link=<L> owed_beats=<结束时 cnt> lv_hist=<n0>,<n1>,<n2>,<n3> owed_max=<..>
[srcfc_dfw] <实例名> role=Coc port=<..> l15_beats_marked=<..>
[srcfc_dfw] <实例名> role=Core first_busy_ns=<..> rd_borrow_issues=<..> l15_issues=<..> wr_borrow_issues=<..>
            mark_flips=<..> mispredict=<..> pool_mismatch=<..> txn_residual=<..> closed_link_cycles=<..>
            wq_max=<..> residual=<rd,rd_pool,l15,l15_pool,wr,wsum,wq>
```

| 字段 | 定义 | 期望 |
| --- | --- | --- |
| `owed_beats` | 结束时 `cnt` | **必须 = 0** |
| `lv_hist` | E2 打出的各等级拍数 | hotspot 读中 level ≥ 1 明显非 0 |
| `l15_beats_marked` | C1 写编码的拍数 | 纯 L1.5 用例 = COC 送出的读 DAT 拍数；无 COC 用例 = 0 |
| `first_busy_ns` | 第一次 `end_cycle().busy` 为真的时间（0 = 从未） | hotspot 读几十 ns 量级 |
| `rd_borrow_issues` | 按 3DIO 窗口发、且 `rd + w > P` 的读数 | 单核读 > 0 |
| `l15_issues` | `on_issue_read` 返回 L15 的次数 | 无 COC 用例 = 0 |
| `wr_borrow_issues` | `wr[L] ≥ wwin` 时仍发出的写数 | 单核写单 HA > 0（说明借用在起作用） |
| `mark_flips` | `on_read_beat` 返回 true 的次数 | 无 COC 用例 **必须 = 0**；纯 L1.5 用例 = 每核碰到的组数（每组恰好 1 次；本仓库 60 核 × 8 组 = 480） |
| `mispredict` | 发射时 kind 与这笔读实际来源（它的 DAT 是否带 COC 编码）不一致的读数 | 无 COC 用例 = 0；纯 L1.5 用例 = 每组第一拍 COC 数据回来前发出的读（本仓库 18–37%） |
| `pool_mismatch` | 每拍末 `!invariant_ok()` 的次数 | **必须 = 0** |
| `txn_residual` | 结束时 `TxnTable::size()` | **必须 = 0** |
| `closed_link_cycles` | Σ 每拍 `hold > 0` 的链路数 | 均匀读不应接近 100%（本仓库读池关闭占比 0–56%） |
| `wq_max` | `wq` 的最大值 | ≤ 2,048；预期均匀写时 > 64、单核写单 HA 时较小（推测，本仓库未计数） |
| `residual` | 结束时七个计数 | **必须全 0** |

---

## 9. 验收（按顺序，每步不过就停下修）

### 9.1 单测（§10）通过

输出 `ok (24314 checks)`（数字随单测改动变化；不能有 FAIL）。

### 9.2 方向与配平（打开开关）

- 单核读一个 HA：DioMonitor 的 `owed_beats` 曲线**必须上下波动**；结束时 `owed_beats == 0`、`txn_residual == 0`、`pool_mismatch == 0`、`residual` 全 0。
- 单核写一个 HA：`wr_borrow_issues > 0`；结束时 `residual` 全 0。`wq_max` 预期远小于均匀写时的值（推测，本仓库未计数），若不是，先查 §7.3 第 7–8 条。
- 纯 L1.5 读（若目标能构造）：`mark_flips` = 每核碰到的组数，`l15_issues > 0`。

### 9.3 关闭时逐位不变（最重要）

关闭开关跑读、写、读写混合和 L1.5 场景，与改动前的输出逐字段比较（makespan、总拍数、平均时延、带宽、所有统计文件）。**必须完全相同。** 不同则说明某个钩子没判 `enabled`、前瞻没有关掉、或 E2 / C1 无条件改写了字段。

### 9.4 标记不影响 L1.5 以外

打开开关，在**没有 COC 流量**的场景（跨 3DIO 的读、写、读写混合）上分别跑 `lwin = 32` 和 `lwin = 0`：结果必须**逐位相同**，且 `mark_flips = 0`、`l15_issues = 0`。不同说明有别的模块写了 COC 编码，或 3DIO 的 DAT 被当成了 COC 拍。

### 9.5 打开后的行为（本仓库同口径的参考量级；n=3 mean / 最差种子，对 off 的 makespan %；拓扑不同时只看方向与量级）

| 场景 | 含义 | 本仓库 | 判据 |
| --- | --- | ---: | --- |
| 均匀写 512 B（mc_l2wr） | 每核写跨 3DIO 的 L2 | −16.3 / −13.1 | 必须明显下降 |
| 均匀读写 1:1 512 B（mc_rw） | 读要等 HBM 填充 | −10.8 / −3.6 | 下降 |
| L2 命中读写 1:1 512 B（l2_rw） | | −12.8 / −9.4 | 下降 |
| 全 L1.5 读 512 B（l15_rd） | 只走 COC | −15.5 / −13.3 | 必须明显下降 |
| 全 L1.5 读 64 B（l15_rd64） | 只走 COC | −3.1 / −2.0 | 不变差（对 srcfc 最差 +1.1） |
| HBM 读 512 B（mc_hbmrd） | | −15.2 / −1.1 | 下降 |
| 128 / 64 B 读写（mc_rw128 / mc_rw64） | 本来就在下限的 1.08 倍 | −1.3 / −0.9、−0.7 / −0.6 | 不变差（最差 ≤ +3%） |
| hotspot 读（l2_rd_hs，f=0.5，6 个热点 HA） | | −38.4 / −36.3 | 必须明显下降 |
| hotspot 读写 512 B（mc_rw_hs） | | −33.8 / −32.5 | 必须明显下降 |
| hotspot 写（mc_l2wr_hs / md_hbmwr_hs） | off 已在下限 1.00–1.01 倍 | +0.5 / +0.7、+0.2 / +0.4 | 允许 ≤ +1%（已确认接受） |
| 单核读单 HA（F2） | | 0 | 不能变差 |
| 单核写单 HA（F2w） | 静态 4 笔写窗口为 4.2 倍 | +1.1 | ≤ +2%；明显变差先看 §7.3 第 7–9 条 |
| 同 die 10 核均匀读（F5） | | −26.2 / −18.2 | 下降 |

hotspot 写的这点劣化来自每链路 32 拍的写私有窗本身（去掉写窗口后与 off 逐位相同），放宽 `wbusy` / `wtot` 或缩短前瞻都不动它。

### 9.6 不变式（每个场景都看）

`pool_mismatch == 0`；所有 Dio `owed_beats == 0`；所有 Core `txn_residual == 0`、`residual` 全 0；无死锁（完成数 = 期望数）；无信用泄漏断言；无 COC 场景 `mark_flips == 0`。

### 9.7 本仓库对参考实现的额外证据（不要求在目标上复现）

- `docs/srcfc_ca_model/srcfc_dfw/diff_vs_soc_sim.cpp`：把 §6 的 `DfwCore` 与仿真器 `TrafficGen` 的真实准入 / 归还 / 标记 / 预分频函数放在同一个随机事件流上逐拍比较（粒度 1 / 2 / 8 拍 × 标记复位两种 × `hold_div` 48 / 3 × 3 个种子 × 40,000 拍，含排空、只收 Comp、只发写数据等负载阶段和 `wbusy` 边界的定向用例）：`ok (75693266 checks, 1638202 issues, 383878 as L1.5)`。
- 变异测试：在头文件里分别植入 14 种单点错误——`wq > wbusy` 改 `≥`、改 `> wbusy + 1`、去掉 wbusy 检查、`wsum + w ≤ wtot` 改 `<`、写完成不减 `wsum`、去掉 L1.5 借用、`rd + w ≤ P` 改 `<`、`l15 < lwin` 改 `≤`、strobe 相位错一拍、去掉 lfloor、不更新标记、标记复位值取反、读完成按当前标记退出、COC 拍也喂等级。前 13 种被差分测试抓到；最后一种在本仓库等价（COC 拍的 CBusy 恒 0），由 §10 的 `test_coc_beats_do_not_gate` 抓到。
- 构建与运行：`docs/srcfc_ca_model/srcfc_dfw/build_diff.sh`（先跑 §10 单测，再跑差分测试）。

---

## 10. 单测（复制到目标仓库，`-I` 指向 §6 头文件所在目录）

```cpp
// test_srcfc_dfw.cpp  —  build: c++ -std=c++17 -O2 -Wall -Wextra -Werror -I <dir> test_srcfc_dfw.cpp
#include <cstdio>
#include <random>
#include <vector>
#include "srcfc_dfw.h"
using namespace srcfc_dfw;

static int g_checks = 0, g_fails = 0;
#define CHECK(c) do { ++g_checks; if (!(c)) { ++g_fails; std::fprintf(stderr, "FAIL %s:%d %s\n", __FILE__, __LINE__, #c); } } while (0)

static Params defaults() { Params p; p.enabled = true; return p; }
static const uint32_t kDio = 0;  // CBusy source of a DAT that came through the 3DIO (anything but kSrcCocL15)

static void test_level_of() {
    Params p;  // 40/64/128, unit 8
    CHECK(level_of(p, 319) == 0); CHECK(level_of(p, 320) == 1); CHECK(level_of(p, 511) == 1);
    CHECK(level_of(p, 512) == 2); CHECK(level_of(p, 1023) == 2); CHECK(level_of(p, 1024) == 3);
    for (uint32_t c = 0; c <= 4095; ++c) {  // same as (cnt >> 3) vs t1/t2/t3
        const uint32_t t = c >> 3;
        CHECK(level_of(p, c) == (t >= 128 ? 3u : t >= 64 ? 2u : t >= 40 ? 1u : 0u));
    }
}

static void test_dio() {
    Params p; DioMonitor d;
    d.on_read_dat(); CHECK(d.owed_beats() == 0);
    d.on_read_req(p, 1); d.on_read_req(p, 8); CHECK(d.owed_beats() == 9);   // 64 B and 512 B reads
    for (int i = 0; i < 9; ++i) d.on_read_dat();
    CHECK(d.owed_beats() == 0);
    d.on_read_req(p, 4000); d.on_read_req(p, 200); CHECK(d.owed_beats() == 4095); CHECK(d.level(p) == 3);
}

static void test_read_beats_512() {
    DfwCore<8> c; c.reset(defaults());
    CHECK(c.read_kind(0) == Kind::DioRead);                       // marks reset to "3DIO"
    for (int i = 0; i < 3; ++i) { CHECK(c.can_issue_read(0, 8)); c.on_issue_read(0, 8); }
    CHECK(c.rd_inflight(0) == 24); CHECK(c.rd_pool_used() == 0);  // P = 24 beats = 3 x 512 B
    CHECK(c.can_issue_read(0, 8)); c.on_issue_read(0, 8); CHECK(c.rd_pool_used() == 8);
    for (int i = 0; i < 23; ++i) { CHECK(c.can_issue_read(0, 8)); c.on_issue_read(0, 8); }
    CHECK(c.rd_pool_used() == 192); CHECK(!c.can_issue_read(0, 8)); CHECK(!c.can_issue_read(0, 1));
    for (int i = 0; i < 3; ++i) c.on_issue_read(1, 8);            // other link: private still OK
    CHECK(c.can_issue_read(1, 1) == false);                       // 25th beat would borrow; pool is full
    c.on_read_done(0, Kind::DioRead, 8); CHECK(c.rd_pool_used() == 184);
    CHECK(c.invariant_ok());
}

static void test_read_beats_64_and_straddle() {
    DfwCore<8> c; c.reset(defaults());
    for (int i = 0; i < 24; ++i) { CHECK(c.can_issue_read(2, 1)); c.on_issue_read(2, 1); }
    CHECK(c.rd_pool_used() == 0);                                 // 24 x 64 B fit in P
    c.reset(defaults());
    c.on_issue_read(3, 8); c.on_issue_read(3, 8); c.on_issue_read(3, 1);   // 17 beats
    CHECK(c.can_issue_read(3, 8));                                // 17 + 8 = 25 > P: takes 1 beat from the pool
    c.on_issue_read(3, 8); CHECK(c.rd_pool_used() == 1); CHECK(c.invariant_ok());
    c.on_read_done(3, Kind::DioRead, 8); CHECK(c.rd_pool_used() == 0); CHECK(c.rd_inflight(3) == 17);
}

static void test_hold_gate() {
    DfwCore<8> c; c.reset(defaults());
    for (int i = 0; i < 3; ++i) c.on_issue_read(0, 8);
    c.on_read_beat(0, 1, kDio);
    CHECK(c.can_issue_read(0, 8));                                // not visible before end_cycle
    Latch l = c.end_cycle(); CHECK(l.busy); CHECK(l.loads == 1); CHECK(c.hold(0) == 4);
    CHECK(!c.can_issue_read(0, 8));                               // borrow blocked
    c.on_read_done(0, Kind::DioRead, 8); CHECK(c.can_issue_read(0, 8));  // private room is never gated
    int open_at = -1;
    for (int i = 0; i < 400 && open_at < 0; ++i) { c.begin_cycle(); if (c.gate_open(0)) open_at = i; }
    CHECK(open_at == 191);                                        // 4 strobes x 48 cycles
}

static void test_coc_beats_do_not_gate() {
    DfwCore<8> c; c.reset(defaults());
    c.on_read_beat(0, 3, kSrcCocL15); c.end_cycle();
    CHECK(c.hold(0) == 0); CHECK(c.mark(0));                      // marks the group, never loads hold
}

static void test_mark_classes() {
    DfwCore<8> c; c.reset(defaults());
    CHECK(c.on_read_beat(4, 0, kSrcCocL15)); CHECK(!c.on_read_beat(4, 0, kSrcCocL15));  // flip once
    CHECK(c.read_kind(4) == Kind::L15Read); CHECK(c.read_kind(5) == Kind::DioRead);
    CHECK(c.on_read_beat(4, 0, kDio)); CHECK(c.read_kind(4) == Kind::DioRead);         // back to 3DIO
    Params r = defaults(); r.mark_reset_l15 = true; c.reset(r);
    CHECK(c.read_kind(0) == Kind::L15Read);
    Params off = defaults(); off.lwin = 0; c.reset(off);
    c.on_read_beat(4, 0, kSrcCocL15); CHECK(c.read_kind(4) == Kind::DioRead);           // no L1.5 class
}

static void test_l15_window_and_pool() {
    DfwCore<8> c; c.reset(defaults());
    c.on_read_beat(0, 0, kSrcCocL15); c.on_read_beat(1, 0, kSrcCocL15);
    CHECK(c.weight(Kind::L15Read, 1) == 3); CHECK(c.weight(Kind::L15Read, 8) == 8);
    for (int i = 0; i < 11; ++i) { CHECK(c.can_issue_read(0, 1)); CHECK(c.on_issue_read(0, 1) == Kind::L15Read); }
    CHECK(c.l15_inflight(0) == 33); CHECK(c.l15_pool_used() == 1); // 11th read: 30 < 32 admits, overshoots by 1
    for (int i = 0; i < 11; ++i) { CHECK(c.can_issue_read(0, 1)); c.on_issue_read(0, 1); }
    CHECK(c.l15_pool_used() == 34); CHECK(!c.can_issue_read(0, 1)); // 34 + 3 > 36
    CHECK(c.l15_inflight(0) == 66);                                // > 63: the group counter needs 7 bits
    CHECK(c.can_issue_read(1, 1));                                 // group 1 below lwin
    CHECK(c.rd_inflight(0) == 0);                                  // L1.5 reads never touch the 3DIO window
    for (int i = 0; i < 4; ++i) { CHECK(c.can_issue_read(1, 8)); c.on_issue_read(1, 8); }
    CHECK(c.l15_inflight(1) == 32); CHECK(!c.can_issue_read(1, 8)); // pool 34 + 8 > 36
    CHECK(c.invariant_ok());
    Params np = defaults(); np.lpool = 0; c.reset(np); c.on_read_beat(0, 0, kSrcCocL15);
    for (int i = 0; i < 4; ++i) c.on_issue_read(0, 8);
    CHECK(!c.can_issue_read(0, 1));                                // lpool 0: no borrow
}

static void test_release_uses_issue_class() {
    DfwCore<8> c; c.reset(defaults());
    const Kind k1 = c.on_issue_read(0, 8);                         // issued as 3DIO
    c.on_read_beat(0, 0, kSrcCocL15);                              // its DAT says L1.5 hit: mark flips
    const Kind k2 = c.on_issue_read(0, 8);                         // next read: L1.5
    CHECK(k1 == Kind::DioRead); CHECK(k2 == Kind::L15Read);
    c.on_read_done(0, k1, 8); CHECK(c.rd_inflight(0) == 0); CHECK(c.l15_inflight(0) == 8);
    c.on_read_done(0, k2, 8); CHECK(c.l15_inflight(0) == 0); CHECK(c.invariant_ok());
}

static void test_write_window_and_borrow() {
    DfwCore<8> c; c.reset(defaults());
    for (int i = 0; i < 4; ++i) { CHECK(c.can_issue_write(0, 8)); c.on_issue_write(0, 8); }
    CHECK(c.wr_inflight(0) == 32); CHECK(c.wr_unsent() == 32);
    CHECK(c.can_issue_write(0, 8));                                // wq 32 <= 64 and total 40 <= 384
    for (int i = 0; i < 4; ++i) c.on_issue_write(0, 8);
    CHECK(c.wr_unsent() == 64); CHECK(c.can_issue_write(0, 8));    // wq == wbusy still borrows
    c.on_issue_write(0, 8); CHECK(c.wr_unsent() == 72);
    CHECK(!c.can_issue_write(0, 8));                               // wq 72 > 64
    CHECK(c.can_issue_write(1, 8));                                // private room on another link
    for (int i = 0; i < 8; ++i) c.on_write_beat_sent();
    CHECK(c.can_issue_write(0, 8));
    c.reset(defaults());
    for (uint32_t l = 0; l < 8; ++l) for (int i = 0; i < 6; ++i) c.on_issue_write(l, 8);  // 384 beats
    for (int i = 0; i < 400; ++i) c.on_write_beat_sent();
    CHECK(c.wr_total() == 384); CHECK(!c.can_issue_write(0, 1));   // total cap
    c.on_write_done(3, 8); CHECK(c.wr_total() == 376); CHECK(c.can_issue_write(0, 8));
    CHECK(c.invariant_ok());
    Params nb = defaults(); nb.wtot = 0; c.reset(nb);
    for (int i = 0; i < 4; ++i) c.on_issue_write(0, 8);
    CHECK(!c.can_issue_write(0, 1));                               // wtot 0: no borrow at all
    Params db = defaults(); db.wq_at_dbid = true; c.reset(db);
    for (int i = 0; i < 9; ++i) c.on_issue_write(0, 8);
    CHECK(c.wr_unsent() == 0); CHECK(c.can_issue_write(0, 8));     // waiting for DBID is not "unsent"
    for (int i = 0; i < 9; ++i) c.on_write_dbid(8);
    CHECK(c.wr_unsent() == 72); CHECK(!c.can_issue_write(0, 8));
    c.reset(defaults()); c.on_write_dbid(8); CHECK(c.wr_unsent() == 0);  // ignored unless wq_at_dbid
}

static void test_txn_table() {
    TxnTable t;
    t.add(7, 5, Kind::L15Read, 8); t.add(9, 2, Kind::Write, 8);
    for (int i = 0; i < 7; ++i) { auto b = t.on_read_beat(7); CHECK(b.tracked); CHECK(!b.last); CHECK(b.e.link == 5); }
    auto b = t.on_read_beat(7); CHECK(b.last); CHECK(b.e.kind == Kind::L15Read); CHECK(b.e.beats == 8);
    CHECK(!t.on_read_beat(9).tracked);                             // a write's id is not a read
    TxnTable::Entry e; CHECK(t.on_write_comp(9, e)); CHECK(e.link == 2); CHECK(!t.on_write_comp(9, e));
    CHECK(t.size() == 0);
}

static void test_random_invariant() {
    Params p = defaults(); p.hold_div = 1;
    DfwCore<8> c; c.reset(p);
    std::mt19937 rng(0x5EED1234u);
    struct Out { uint32_t link; Kind kind; uint32_t beats; };
    std::vector<Out> rd, wr;
    uint64_t borrows = 0, l15 = 0;
    for (int step = 0; step < 20000; ++step) {
        c.begin_cycle();
        for (int k = 0; k < 3; ++k) {
            const uint32_t L = rng() % 8, beats = (rng() % 3 == 0) ? 1 : 8;
            if (rng() % 2) {
                if (c.can_issue_read(L, beats)) {
                    if (c.read_kind(L) == Kind::DioRead && c.rd_inflight(L) + beats > p.priv) ++borrows;
                    const Kind kd = c.on_issue_read(L, beats);
                    if (kd == Kind::L15Read) ++l15;
                    rd.push_back({L, kd, beats});
                }
            } else if (c.can_issue_write(L, beats)) {
                c.on_issue_write(L, beats); wr.push_back({L, Kind::Write, beats});
            }
        }
        for (int k = 0; k < 3; ++k) {
            const uint32_t L = rng() % 8;
            c.on_read_beat(L, rng() % 4, rng() % 3 == 0 ? kSrcCocL15 : kDio);
            c.on_write_beat_sent();
            if (!rd.empty() && rng() % 2) {
                const size_t i = rng() % rd.size();
                c.on_read_done(rd[i].link, rd[i].kind, rd[i].beats); rd.erase(rd.begin() + long(i));
            }
            if (!wr.empty() && rng() % 2) {
                const size_t i = rng() % wr.size();
                c.on_write_done(wr[i].link, wr[i].beats); wr.erase(wr.begin() + long(i));
            }
        }
        c.end_cycle();
        CHECK(c.invariant_ok());
    }
    for (auto& o : rd) c.on_read_done(o.link, o.kind, o.beats);
    for (auto& o : wr) c.on_write_done(o.link, o.beats);
    CHECK(c.invariant_ok()); CHECK(c.rd_pool_used() == 0); CHECK(c.l15_pool_used() == 0); CHECK(c.wr_total() == 0);
    for (uint32_t L = 0; L < 8; ++L) CHECK(c.rd_inflight(L) == 0 && c.l15_inflight(L) == 0 && c.wr_inflight(L) == 0);
    CHECK(borrows > 0); CHECK(l15 > 0);
}

int main() {
    test_level_of(); test_dio(); test_read_beats_512(); test_read_beats_64_and_straddle(); test_hold_gate();
    test_coc_beats_do_not_gate(); test_mark_classes(); test_l15_window_and_pool(); test_release_uses_issue_class();
    test_write_window_and_borrow(); test_txn_table(); test_random_invariant();
    if (g_fails) { std::fprintf(stderr, "%d of %d check(s) failed\n", g_fails, g_checks); return 1; }
    std::printf("ok (%d checks)\n", g_checks);
    return 0;
}
```

---

## 11. 排查表

| 现象 | 最可能原因 | 查什么 |
| --- | --- | --- |
| 打开开关 hotspot 读没有效果 | ① E2 没写等级；② E2 被拒时也递减，`cnt` 恒 0；③ 中途有模块把 CBusy 清零；④ 3DIO 的 DAT 被当成 COC 拍（等级被忽略） | §4.1、§7.6；`lv_hist` 是否全 0，`mark_flips` 是否非 0 |
| `owed_beats` 结束非 0 | E1/E2 不配对；`B_mon` 与实际拍数不符 | §5.2 第 2 条 |
| 无 COC 场景 `mark_flips > 0` | 3DIO、HA 或别的模块写了 COC 编码；COC 转发的 miss 也带了编码 | §4.2、§7.6 第 3 条 |
| L1.5 用例没有收益、`l15_issues = 0` | C1 没接上；编码在路上被改写；`lwin = 0` | §4.2、§7.6 |
| L1.5 用例明显变差（+10% 以上） | 前瞻不是 16 或没实现；`lfloor` 太大；G 映射不对（COC 读全落在一个组） | §4.7、§5.2 第 6 条、Q9 |
| `l15` 或 `rd` 计数漂移、某类读最终发不出去 | 按当前标记退出窗口（规则 4）；kind 没存进跟踪项 | §4.5、§7.8 |
| 均匀写没有收益 | 写在 CompDBIDResp（数据之前）就退出窗口；`wq` 在发射时就减掉（W1 落点错） | §7.3 第 7、9 条 |
| 单核写单 HA 慢到数倍 | `wq` 把等 DBID 的时间计进去了；W1 没调用（`wq` 只增不减）；`wtot` 太小 | §7.3 第 7–8 条；`wq_max` |
| `residual` 里写计数非 0 | 写的完成响应漏收；DBID 响应被当成 Comp 退出了两次（饱和减法掩盖了一次） | Q12 |
| `txn_residual > 0`、最终死锁 | 被拒的请求被单槽覆盖丢失；`B_req` 与实际拍数不符 | §7.3 第 3 条 |
| 慢慢卡死、信用越来越少 | 拒绝发生在信用扣减之后 | §7.3 第 1 条 |
| `pool_mismatch ≠ 0` | 绕过 `DfwCore` 直接改了计数；发射失败时也调了 `on_issue_*` | §7.3 第 2 条 |
| 读借用永远关、单核读变慢 | R1 没有每拍调用；`hold_div` 换算错 | §5.2 第 1 条 |
| 64 / 128 B 流量明显变慢 | 窗口按笔数而不是拍数；拍宽不是 64 B 但窗口没换算 | §5.2 第 2 条 |
| HBM 读在长延迟平台上变差、均匀读池子关闭占比很高 | 阈值没按 RTT 缩放 | §5.2 第 4 条 |
| 关闭时结果变了 | 某钩子没判 `enabled`；前瞻在关闭时仍乱序；E2 / C1 无条件写字段 | §7.4、§9.3 |

---

## 12. 禁止事项（常见跑偏）

- 禁止按笔数计任何窗口；所有窗口、池、`wq` 都按拍。
- 禁止让 AIC 在发射时"猜"一笔读会不会命中 L1.5（按目标、按地址范围等）；分类只来自 COC 回来的编码。
- 禁止读完成时按当前标记退出窗口；必须用发射时的类别。
- 禁止把 COC 拍的 CBusy 当作 3DIO 拥塞信号。
- 禁止在写的合并响应（数据之前的 CompDBIDResp）上退出写窗口；禁止把等 DBID 的时间计进 `wq`。
- 禁止让请求方直接读取 3DIO 或 COC 的内部状态；跨模块只通过 DAT 上的 CBusy 与源编码。
- 禁止把 3DIO 读私有检查（`rd + w ≤ P`）与 L1.5 / 写的私有检查（`n < win`）"统一"。
- 禁止在门关闭时把窗口压到 P 以下，或在 hold 期间因为收到 level 0 就清 hold。
- 禁止在拍内立即生效等级（必须拍末锁存）。
- 禁止在信用扣减之后才做准入拒绝；禁止拒绝时丢弃或重新生成请求。
- 禁止前瞻跨同地址重排。
- 禁止改动 snoop、已有的其他流控 / 拥塞控制。
- 禁止为了让结果"好看"调参数；先让 §9.6 的不变式全部成立，再按 §5.2 的物理含义换算参数。

---

## 13. 已否决的替代方案（不要"改进"回去）

数字为本仓库实测，对 off 的 makespan %（除注明外单种子筛选）。

| 方案 | 结果 | 否决原因 |
| --- | --- | --- |
| pcb 原样（笔数窗口 P = S = 12 笔，前瞻 4）放到 off 底座 | 64 B 读写 +3.1%，L2 读 +1.6% | 笔数窗口对小粒度不对 |
| 静态读窗口 4 / 6 笔 + 前瞻 16 | 512 B L1.5 读 −24 / −18%；64 B 读写 +154 / +66% | 必须按拍 |
| 读侧 P = 48 拍 | L2 读少 4–5 个点 | 私有窗太大，均匀时压不住 |
| 读侧 S = 96 拍 | HBM 读最差种子 +13.6% | 池子不够单核时延积 |
| 阈值 t1 = 56 | hotspot 读比 pcb 差 4.1% | 检测太晚 |
| 静态写窗口 4 笔，不借 | 均匀写 −26%，但单核写单 HA 4.2 倍、hotspot 写 +7.7% | 必须能借 |
| 写池常开 | 均匀写只 −16.5%，读写混合 +4.4% | 均匀时也被借满 |
| 3DIO 欠写计数经 Comp 的 CBusy 门控写借用 | 均匀写 −18.7%；阈值调低更差 | 信号滞后一个写 RTT，且要多一组 3DIO 计数器 |
| 只用 wtot（无 wbusy） | 均匀写 −13…−14.5% | 均匀时借用挡不住 |
| L1.5 读不单独计（放在 3DIO 读窗口里） | 64 B L1.5 读 +1.2 / +2.8%（n=3），对 srcfc +1.9 / +5.1% | 3DIO 窗口对 40 ns 的 COC 太大 |
| L1.5 按目标分类（v1） | 64 B L1.5 读 −7.9%，512 B −17.9% | AIC 发射时做不到（已确认） |
| COC 欠拍计数做 CBusy + 读权重下限 rfloor 2 | 选中的配置在留出种子上 64 B L1.5 读对 srcfc +3.2 / +5.4% | 靠池子 78–83% 时间关闭撑着，对种子敏感；COC 还要 4,032 bit |
| 标记复位为 L1.5 | 64 B L1.5 读 −7.9%（同 v1），但 128 B 读写有 4 格不再通过、1 格变差（mean +0.1…+1.2%） | 跨 3DIO 的读在第一拍数据回来前被塞进 L1.5 窗口 |
| L1.5 窗口 lwin 24 / lpool 24 | 512 B L1.5 读更好，64 B 对 srcfc +0.3% | 未过 |
| lfloor 4 / 1 | 64 B L1.5 读 +40.7% / +1.2%（n=3） | 每组笔数不单调，3 是唯一过的值 |
| 前瞻 4 | L1.5 窗口 16 拍时 512 B L1.5 读 +147%（前瞻 16 为 +11%） | 分块映射下跳不出去 |
| 保留 srcfc 顶层环静态限速 | 512 B 读写 +9.1%，均匀写 +6.5%（srcfc 本身） | 瓶颈不在顶层环；已确认可以去掉 |

---

## 14. 证据边界与开放项

### 14.1 证据边界

- 全部结论来自周期级仿真（1 bottom + 6 top die，60 核，96 HA），**没有 RTL**；面积是寄存器位数代理。
- 一种 HA→链路分块映射（12 个 HA 一块）；没有真实地址交织下的数据。真实交织下 P、S、写窗口、lwin 都要重调（分块映射是前瞻需要 16 项的原因之一）。
- 新用例每格 n=3；HBM 延迟敏感性只有一个种子；筛选大多单种子；读侧与写侧参数没有留出复核。L1.5 的两个用例在 9 个种子（含新的 6–8）上都通过，但 64 B L1.5 读对 srcfc 的余量不大（种子 3–5：−0.8 / +0.3%）。
- **标记的前提**：本仓库的场景要么全是 L1.5 命中、要么全不经过 COC。命中与不命中在同一组里交替时，命中的读会进 3DIO 窗口（回到 off 的行为），不命中的读会进 L1.5 窗口（每组约 11 + 12 笔 64 B，跨 3DIO 时偏紧）。**没有混合用例的数据。**
- 误分类集中在每组第一拍 COC 数据回来之前；本仓库用例闭环、t≈0 全部发出、64 B L1.5 读全程只约 230 ns，启动段占比被放大（推测长时间负载里占比小得多，未测）。
- 本仓库不建模 DBID 等待（§7.3 第 8 条）、同地址保序（§4.7）、L1.5 写、COC 转发 miss。
- 已知小退步（对 pcb）：hotspot 读 HR1 / HR2 +1.7 / +2.2 个点、单核均匀读 F1 +3.3 个点、单核写单 HA +1.1%；有 4 个 hotspot 格子（两个纯写、两个 128 B 读写）对 off 或 srcfc 的 mean > 0（≤ +0.62%，最差种子 ≤ +1.93%）。

### 14.2 等硬件确认（⚠）

| # | 项目 | 本文按什么实现 |
| --- | --- | --- |
| H1 | 3DIO 欠读计数并写入读 DAT 的 CBusy | §4.1（与 pcb 相同） |
| H2 | COC 在 L1.5 命中的读 DAT 上写源编码；COC 若转发 miss，转发的 DAT 不带编码；顶层环上没有别的模块改写它 | §4.2、§7.6 |
| H3 | 每读跟踪项多存 1 bit，或 TxnID 分段（分配器能否分段、两段各多少项） | §7.8，默认方式 A |
| H4 | 前瞻 16 项跳选、一拍内找到第一个可发项；只跨不同地址重排 | §4.7 |
| H5 | t1/t2/t3 可编程，按实际 HBM 延迟定 | §5.2 第 4 条 |
| H6 | 写数据是否等 DBID；"收齐写数据后"的完成响应 | §7.3 第 8–9 条 |
| H7 | 同一链路组上 L1.5 命中与不命中的混合程度（决定标记准确率） | §14.1 |
| 已确认 | AIC / NI 按拍计在途；`wq` 可加、可在 NI；去掉 srcfc 静态限速并扣减面积；L1.5 命中只能由 COC 判断；hotspot 写小幅劣化与面积可接受 | — |

---

## 15. 交付报告模板（实现完成后填写）

```
## srcfc_dfw 实现报告
- 目标模型/分支/构建与运行入口：
- Q1..Q14 的答案（每条一行，带 文件:函数）：
- 新增文件：
- 修改点（E1、E2、C1、R1、W1、R2、R3、R4、前瞻 各一行：文件:函数，做了什么）：
- DfwCore 粒度：每 core 共享 / 每端口（参数取值及理由）；放在 AIC 还是 NI：
- 链路组 G 的来源（请求方、3DIO、COC 是否同一映射）：
- CBusy / 源编码通路：其他写入者检查结果；COC 是否转发 miss；用的哪个字段：
- 写路径：写数据是否等 DBID（wq 的计法）；退出写窗口用的哪个响应：
- 每笔读的窗口类别：方式 A / B（B 的段大小）：
- 前瞻：深度、共享队列还是每端口、同地址保序怎么保证；未实现的原因：
- 参数（hold_div 换算、拍宽、B_mon、B_req、P/S、t1-t3、写参数、L1.5 参数是否重调及依据）：
- 是否改了头文件（只允许改 namespace）；wq_at_dbid 取值：
- §10 单测：命令与输出
- §9.2 方向与配平：owed_beats 曲线、单核写的 wr_borrow_issues / wq_max、结束值
- §9.3 关闭逐位不变：比较方式与结果
- §9.4 lwin 32 / 0 在无 COC 场景逐位相同：结果
- §9.5 场景结果表（场景 / 关闭 / 打开 / makespan 变化 / first_busy_ns / mark_flips / mispredict）
- §9.6 不变式：pool_mismatch、owed_beats、txn_residual、residual、死锁
- ⚠ 各项（§14.2）在目标模型上的实际情况：
- 停下来过的问题与结论：
```
