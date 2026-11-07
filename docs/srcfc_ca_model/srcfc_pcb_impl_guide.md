# srcfc_pcb 实现指南：原理、微架构与周期级实现规格

> 版本 2026-11-07 · 面向读者：在**另一个 SoC 的周期精确（cycle accurate, CA）模型**中实现 srcfc_pcb 的编码 agent
> 本文自包含：不需要访问本仓库其他文件即可完成实现。文中的 C++ 参考实现（§6）与单测（§10）已在本仓库编译并通过。
> 本仓库的原始资料（仅供追溯，不要求读）：`docs/srcfc_ca_model/srcfc_pcb_design.md`、`srcfc_pcb_uarch.md`、
> `srcfc_pcb_port_playbook.md`、`include/TSrcfcPcb.h`、`tests/soc_sim/platform/LinkBusyWindow.h`。

---

## 0. 给实现 agent 的阅读与工作规则（必读）

1. **按顺序读完 §1–§5 再写代码。** §1–§3 讲"为什么"，§4–§5 讲"每一拍做什么"，§6 是可直接复制的代码，§7 是集成步骤。
2. **"必须 / 禁止"是硬约束。** 文中标 **必须** 的条目不能省略或改写；标 **禁止** 的做法一律不做。
3. **默认关闭。** 所有新逻辑由一个开关 `enabled` 控制，默认 `false`。关闭时，模型的所有输出必须与改动前**逐位相同**。
4. **复制 §6 的头文件，不要重写。** 只允许改 namespace 与参数来源；不要"顺手优化"其中任何一行。
5. **不要发明目标模型里没有的 API。** 找不到 §7.1 的任一落点时，停下来写报告说明看到了什么，不要猜。
6. **小步提交，每步编译、每步跑 §9 的检查。** 一步不过，不进入下一步。
7. **只改读路径。** 写请求、写数据、snoop、本地（不跨 die 链路）的读都不经过本方案。

---

## 1. 背景与要解决的问题

### 1.1 系统形态（本仓库建模的 SoC，作为术语基准）

```
  top die ×6（每 die 10 个 AI core，每 core 2 个 AIC 请求端口；8 条 3DIO 链路 link0..link7）
      │  读 REQ 下行 ↓           ↑ 读 DAT 上行（512 B 一笔读 = 8 拍 × 64 B）
  3DIO Mux（die-to-die 链路，每条 80 B/ns，Mux 时钟 2.5 GHz）
      │
  bottom die（96 个 HA / home agent，HBM 侧；HA→链路为分块映射：每 12 个 HA 走同一条链路）
```

- **请求方**：top die 上的 AIC 端口（AI core 的读写请求口），时钟 1.5 GHz（0.667 ns/拍）。
- **瓶颈资源**：die 间链路（3DIO）。一条链路被多个核同时读同一组 HA 时（incast / hotspot），链路上堆积几百笔读，延迟暴涨、整体 makespan 变差。
- **已有机制**：`srcfc`（源端令牌/限速，作用于写）。srcfc_pcb **只新增读侧的准入控制**，不改 srcfc 的任何东西。目标 SoC 若没有 srcfc，pcb 可以独立存在。

术语映射（实现时把左列换成目标模型里的对应物）：

| 本文术语 | 含义 | 目标模型中可能叫 |
| --- | --- | --- |
| AIC 端口 / core | 发读请求的源（请求方 RN） | RN-F/RN-I 端口、DMA 引擎、cluster port |
| 3DIO 链路 L | 读请求必经的、会成为瓶颈的共享链路 | D2D link、chiplet bridge、UCIe lane group、CXL port |
| 3DIO 顶侧 | 链路在**请求方一侧**的端点 | link TX/RX 适配器、bridge 的 near-side |
| HA | 读的完成方（数据源） | HN-F / SN / memory controller |
| 读 DAT 拍 | 读数据返回的一个数据 flit | CompData beat、R-channel beat |
| CBusy | DAT flit 上的 2 bit 拥塞字段 | CHI `CBusy`；没有就用 2 bit 边带 |

### 1.2 现有方案的两个缺口

基线方案（一个静态窗口 W：每核每链路最多 W=12 笔在途读）：

- **(a) 少核时窗口太小。** 带宽时延积（BDP）：

  ```
  W_min = 链路带宽 × 空载 RTT ÷ 每笔读字节 = 80 B/ns × 109.5 ns ÷ 512 B = 17.1 → 18 笔
  ```

  单核读一条链路时 W=12 < 18，链路吃不满，实测 makespan 慢 40.9%。

- **(b) 多核时收窗太慢。** 前一代自适应方案 psw（私有窗 12 + 共享池 12，按 128 ns epoch 统计完成数、用 Little 定律估 RTT、连续 2 个 epoch 才判拥塞）首次判到拥塞要 **256 ns**。这段时间里 10 个核各自把窗口放满，链路上已堆几百笔读。

**目标：拥塞一出现就收窗（几十 ns 内），不拥塞就放窗（单核可到 18–24 笔），多核争一条链路时稳定在 12 附近。**

---

## 2. 原理

### 2.1 一句话

> **在链路的请求方一端，数这条链路"还欠多少读数据"；把它量化成 0..3 的等级，随每拍读数据带回请求方；请求方保留私有窗口 P 不动，只在链路不忙时才允许从共享池借额外的并发，并且一旦看到"忙"就在一段保持时间内禁止借用。**

### 2.2 为什么用"欠拍数"作拥塞信号

在链路请求方一端维护计数 `cnt`：

- 读 REQ 下行通过链路时：`cnt += 这笔读将返回的数据拍数`
- 读 DAT 每拍上行通过链路时：`cnt -= 1`

于是 `cnt` = 该链路上**已请求、未返回**的读数据总量，包括：请求在途、在 HA 排队、数据在返程上、在 Mux FIFO 里排队。由 Little 定律：

```
欠读笔数 = cnt / 每笔拍数 = 吞吐 × 往返时延
```

当欠读笔数显著超过 BDP（≈18 笔）时，多出来的部分只能是**排队**——这正是源端要压掉的量。对比：

- 用 Mux FIFO 占用做信号：FIFO 只有约 5 项，饱和得早、分辨率低，实测 hotspot 读只 −6.2%、均匀读反而 +16.3%（否掉）。
- 用核内完成计数估 RTT（psw）：要等一个 epoch 的统计，检测 256 ns（太慢）。
- 欠拍计数：每拍都有值、反映总量、**下一拍返回的读数据就能带回**，首次检测 45–73 ns。

### 2.3 为什么"私有窗 + 共享池"，而且只门控借用

- **私有窗 P**（每链路）：任何时候、任何拥塞状态下，一个核在一条链路上都至少能有 P 笔在途读。这保证**不饿死、公平**（多核争用时每核都停在 P 附近）。
- **共享池 S**（每核，跨链路共享）：在途超过 P 的部分必须从池里借。P+S=24 ≥ 18，所以单核时能吃满链路。
- **只门控借用**：链路忙时关闭的只是"超出 P 的部分"，而不是把窗口降到 P 以下。因此门控错误的最坏后果是退化为静态 W=P，不会死锁、不会饿死。

### 2.4 为什么需要"保持"（hold）

只看"最近一拍的等级"开关池子，检测快但会抖：排队一散，几十 ns 后池子重新打开，下一波突发又把链路借满（实测 F5 场景只 −17.8%）。因此：收到忙等级后把该链路的 `hold` 装成 4，每 32 ns 减 1，`hold==0` 才允许借用——**一次忙信号至少关闭借用 96–128 ns**。

保持时间的取舍（实测）：64 ns 压不住突发；**128 ns 最好**；256 ns 反而差（排队散后池子还关着，均匀读下 75–86% 时间池子关闭，链路吃不满）。原则：**保持要长到压住突发，但不能长过排队本身。**

### 2.5 为什么不加线

等级只有 2 bit，放在读 DAT flit 已有的 `CBusy` 字段里。由于每笔读有多拍数据、每拍都带等级，请求方每收到一拍就得到一次最新的链路状态，不需要单独的反馈通道。前提：从链路顶侧到请求方这一段，**没有别的模块会改写 CBusy**（见 §7.5）。

### 2.6 稳定性直觉

- 负反馈环：借用多 → 欠拍数上升 → 等级 ≥1 → 关闭借用 128 ns → 欠拍数回落 → 重新开放。
- 反馈延迟 ≈ 一次返程延迟（几十 ns），远小于保持时间（128 ns），所以环路不会因延迟振荡。
- 有下限 P 兜底，所以环路的最坏状态是"静态 W=P"，与基线相同。

---

## 3. 方案总览（架构）

```
请求方（每 core 一套 PcbCore；core 的多个端口共享）                链路请求方一端（每条链路一套 DioMonitor）
┌──────────────────────────────────────────────────┐            ┌──────────────────────────────────────┐
│ 发射队列（每 core，前瞻 4 项）                     │            │                                      │
│     │ 取前 4 项中第一个 can_issue(L) 为真的读       │  读 REQ    │  E1: 读 REQ 下行被链路接收：           │
│     ▼                                            │ ─────────► │      cnt = min(cnt_max, cnt + beats) │
│ 准入 can_issue(L):                                │            │                                      │
│   inflight[L] < P                                │            │  E2: 读 DAT 一拍上行被顶层网络接收：   │
│   || (pool_used < S && hold[L] == 0)             │            │      flit.CBusy = level(cnt)  ← 先    │
│                                                  │  读 DAT     │      cnt = max(0, cnt - 1)    ← 后    │
│ 每链路：inflight 5b, hold 3b, 等级锁存 2b          │ ◄───────── │                                      │
│ 每 core：pool_used 4b, 预分频 6b (÷48)            │ (CBusy=lv) │  level: cnt ≥ t3·B→3, ≥t2·B→2,        │
│                                                  │            │         ≥ t1·B→1, 否则 0 (B=每笔拍数)  │
│ 收到读 DAT：同拍取最大等级；拍末锁存；              │            └──────────────────────────────────────┘
│   等级 ≥ gate → hold[L] = 4                       │
│ 每 48 拍 strobe：hold[L] = max(0, hold[L]-1)      │
└──────────────────────────────────────────────────┘
```

两个硬件块，只通过读 DAT 上的 CBusy 耦合；**禁止**请求方直接读取链路侧的计数器（那不是可实现的硬件）。

---

## 4. 微架构

### 4.1 链路侧：DioMonitor（每条链路一个，放在请求方一端）

| 字段 | 位宽 | 复位 | 说明 |
| --- | ---: | ---: | --- |
| `cnt` | 12 | 0 | 欠读数据拍数，饱和于 4095，不回绕、不借位 |
| 阈值 t1/t2/t3 | 常数 | — | 单位"笔"，默认 40/64/128；硬件中为常数比较器 |

更新规则（链路侧时钟，本仓库 2.5 GHz）：

| 事件 | 时刻 | 动作 |
| --- | --- | --- |
| **E1** 读 REQ 下行 | REQ **确实**被链路（下行 FIFO / 对端信用）接收的那一拍 | `cnt = min(cnt_max, cnt + beats)`，`beats` = 这笔读在**本监测点**将返回的数据拍数 |
| **E2** 读 DAT 上行 | 一拍读 DAT **确实**被请求方一侧的网络接收的那一拍 | ① `flit.CBusy = level(cnt)`；② `cnt = max(0, cnt − 1)` |

规则细节：

- **只计读。** 写 REQ、写 DAT、响应、snoop 都不碰 `cnt`。
- **E1 必须在"确实下行"之后。** 不能在"准备发出"时就加：请求若被拒/重试，计数会多加且永远回不来。
- **E2 必须先算等级再减。** 等级包含本拍自身。
- **E2 被拒（对端无信用、flit 留在队头重试）时，不改 `cnt`、不算一次。** 下一拍重试时按当时的 `cnt` 重新算等级。重复递减会让 `cnt` 越来越小、最终恒 0，表现为"打开开关没有任何效果"。
- **同一拍内 E1 先于 E2 处理**（本仓库的选择：同拍刚下行的读先计入，可能把本拍的等级抬高一档；最多早一拍，不影响结论）。
- 等级计算：

  ```
  B = 每笔读在本监测点的拍数（本仓库 8）
  level = cnt ≥ t3·B ? 3 : cnt ≥ t2·B ? 2 : cnt ≥ t1·B ? 1 : 0
  ```

  当 B=8 时这与 "`(cnt >> 3)` 与 t1/t2/t3 比较" 完全等价（硬件为 9 bit 比较器）。

### 4.2 请求方：PcbCore（每 core 一个；core 的所有请求端口共享同一个）

| 字段 | 位宽 | 数量 | 复位 | 说明 |
| --- | ---: | ---: | ---: | --- |
| `inflight[L]` | 5 | ×链路数 | 0 | 每链路在途读笔数（若目标模型已有同义计数，复用它） |
| `hold[L]` | 3 | ×链路数 | 0 | 保持计数，装载值 `hold`=4，0 = 门开 |
| `cb_lv[L]` | 2 | ×链路数 | 0 | 最近一次锁存的等级（仅 `hold==0` 配置时参与判断） |
| `cb_new[L]` | 3（含"无"） | ×链路数 | 无 | 本拍收到的最大等级，拍末清为"无" |
| `pool_used` | 4 | 1 | 0 | 已借出的池名额，≤ S |
| `prescaler` | 6 | 1 | 0 | ÷`hold_div` 计数器 |

**不变式（必须每拍成立）**：`pool_used == Σ_L max(0, inflight[L] − P)`，且 `pool_used ≤ S`。

### 4.3 请求方逐拍时序（顺序是语义的一部分，必须照做）

每个请求方时钟拍（本仓库 AIC 1.5 GHz）按以下 4 步执行：

```
① BEGIN（拍首）
     若 prescaler == hold_div − 1：对每条链路 hold[L] = max(0, hold[L] − 1)    （strobe）
     prescaler = (prescaler + 1) mod hold_div
     —— 先递减再发射：hold 到期的那一拍就能借用，不多等一拍

② ISSUE（发射）
     对每个候选读请求（跨链路的读，目标链路 L）：
       can_issue(L) = inflight[L] < P  ||  (pool_used < S && gate_open(L))
       gate_open(L) = (hold > 0) ? hold[L] == 0 : cb_lv[L] < gate
       允许：若 inflight[L] ≥ P 则 pool_used += 1（用"加一之前"的值判断）；然后 inflight[L] += 1
       拒绝：该请求原样留在发射队列，不消耗任何信用、不丢弃、不重新生成

③ RECEIVE（收读数据，对本拍收到的每一拍读 DAT）
       L = 该事务发射时记录的链路
       cb_new[L] = max(cb_new[L], min(flit.CBusy, 3))
       若这是该事务的最后一拍：
          若 inflight[L] > P 且 pool_used > 0：pool_used −= 1   （用"减一之前"的值判断）
          inflight[L] −= 1

④ END（拍末锁存，寄存器语义）
     对每条本拍收到过读 DAT 的链路 L（cb_new[L] ≠ 无）：
          cb_lv[L] = cb_new[L]
          若 cb_lv[L] ≥ gate 且 hold > 0：hold[L] = hold      （重装，不叠加）
          cb_new[L] = 无
     —— 本拍锁存的等级/hold，下一拍的 ISSUE 才看得到
```

要点逐条解释：

| 要点 | 原因 / 错误后果 |
| --- | --- |
| 第 P+1 笔才算借用（`inflight_before ≥ P`） | P=12 时第 13 笔借用，`pool_used` 0→1。用"加一之后"的值会多借一笔，不变式破坏 |
| 归还用"减一之前"的值（`> P`） | 借来的那笔完成时 inflight 仍含它自己（≥P+1）。先减再判会少还一个，`pool_used` 慢慢漂高直到池永远满 |
| 等级在拍末锁存 | 寄存器语义；同拍收到并立即生效会让模型比硬件快一拍 |
| 同拍多拍取最大等级，hold 只装一次 | 等级是链路级状态，取最坏值 |
| 门关闭时已发出的借用读继续 | 只是不再借新的；私有 P 不受影响 |
| hold 运行中再收到忙等级 | 重装为 4（不叠加），最长 hold×32 ns |
| 低于 gate 的等级不清除 hold | hold 只靠 strobe 递减；这保证"至少关 96–128 ns" |
| 释放的名额本拍不可再用 | ISSUE 在 RECEIVE 之前，所以 c 拍释放的名额 c+1 拍可用 |

### 4.4 前瞻（lookahead，4 项）

请求方的发射队列按顺序轮询 HA；HA→链路是分块映射（12 个连续 HA 落在同一条链路），所以队头往往连续 12 笔都打同一条链路。若队头被准入拒绝而严格顺序等待，整个 core 被一条忙链路拖住。

规则：

```
在发射队列的前 min(4, 队列长度) 项中，从队头开始找第一个"可发射"的项：
   - 跨链路读：can_issue(L) 为真
   - 其余请求（写、本地读）：恒为可发射（不受 pcb 约束，但仍受目标模型原有的信用/流控约束）
找到则发射该项并从队列中移除，其余项相对顺序不变；找不到则本拍该端口不发。
```

- 本仓库参考实现中，一个 core 的两个端口共享一个按 core 配额预生成的目标序列（交替分配给两个端口），前瞻在这个共享序列的前 4 项里找。
- 实测：去掉前瞻 F1（单核均匀读）退化 +11.7%；保留则 −0.2%。
- **如果目标模型的请求队列结构上不支持乱序取项（例如单槽缓冲）**：先不做前瞻，按严格队头阻塞实现，在报告中写明"未实现前瞻"。不要自行发明队列结构。本仓库 ESL 移植就是这种情况（均匀读 makespan +2.2%）。

### 4.5 跨时钟

链路侧（2.5 GHz）与请求方（1.5 GHz）不同时钟。等级随 flit 走，在请求方按请求方时钟锁存，不需要任何握手或同步器模型。

### 4.6 一次检测的时间线（示例，便于自查）

```
t=0        10 个核同时开始读同一组 HA（同一条链路 L）；每核在 L 上立即发到 P+S=24 笔
t≈5–20ns   链路 L 的 cnt 越过 t1·B = 40×8 = 320 拍（欠读 ≥ 40 笔）
t≈?        链路侧下一拍上行的读 DAT 被打上 level ≥ 1
t+返程     请求方收到该拍；当拍 END 锁存，hold[L]=4
下一拍     所有收到该拍的核停止在 L 上借用（私有 12 笔照常）
实测       首次检测（first_busy_ns）45–73 ns；psw 为 256 ns
之后       hold 每 32 ns 减 1；只要链路仍欠 ≥ 40 笔，每拍返回的数据都会把 hold 重装回 4
```

### 4.7 面积（寄存器位代理，非综合面积）

| 位置 | 内容 | bit |
| --- | --- | ---: |
| 每 core 新增 | hold 3×8 + pool_used/比较 8 + 预分频 6 + P/S 8 + 前瞻 56 + inflight/比较 80（srcfc 已有部分）… | 228（含 srcfc 原有 46） |
| 每链路 | cnt 12 + 阈值比较 9 | 21 |

比 psw 少 25 bit/core（删掉了完成计数、Little 比较、epoch 计时器）。

---

## 5. 参数

### 5.1 本仓库验证过的默认值

| 参数 | 值 | 单位 | 含义 |
| --- | ---: | --- | --- |
| `priv` (P) | 12 | 笔 / (core, 链路) | 私有在途读 |
| `pool` (S) | 12 | 笔 / core | 共享借入名额 |
| `gate` | 1 | 等级 | 锁存等级 ≥ gate 即关闭借用 |
| `hold` | 4 | strobe | hold 装载值；0 = 不用 hold，直接按锁存等级门控 |
| `hold_div` | 48 | 请求方时钟拍 | 每 48 拍一个 strobe（1.5 GHz 下 32 ns） |
| `t1/t2/t3` | 40/64/128 | 欠读笔数 | 等级阈值 |
| `beats_per_txn` (B) | 8 | 拍 | 512 B 读 / 64 B 拍 |
| `cnt_max` | 4095 | 拍 | 12 bit 饱和 |
| `lookahead` | 4 | 项 | 前瞻深度 |
| 写 | 不作用 | — | 写路径完全不变 |

### 5.2 迁移到另一个 SoC 时怎么换算（按顺序做）

参数的**物理含义**以时间（ns）和笔数表达；换平台时按物理含义换算，不要照抄拍数：

1. **hold_div（必须换算）**：保持一个 strobe = 32 ns。

   ```
   hold_div = round(32 ns × f_req_GHz)        # f_req = 运行 PcbCore 的时钟频率
   1.5 GHz → 48；2.0 GHz → 64；2.5 GHz → 80；1.0 GHz → 32
   ```

   注意：本仓库的 ESL 移植把 PcbCore 跑在 0.4 ns/拍 的网络时钟上但沿用了 48，实际 strobe=19.2 ns、hold≈77 ns，未重调。**不要重复这个错误。**

2. **B（beats_per_txn）**：分别确定两个量，二者可以不同：
   - `B_mon`：一笔读在**链路监测点**返回的 DAT 拍数（E1 加的量，E2 每拍减 1）。
   - `B_req`：一笔读在**请求方**收到的 DAT 拍数（用于判断"最后一拍"）。
   跨 die 时 flit 宽度可能变化（本仓库 bottom die 128 B/flit、top die 64 B/flit）。两个量各自必须等于该点实际流过的拍数，否则 `cnt` 不归零或事务提前/永不释放。
   优先从请求 flit 的长度字段取值（CHI 的 `Size`；本仓库用了 `flit_paid`），取不到时用常数，并加防御钳位（0 或不合理大时回退到常数）。

3. **P、S（只在 BDP 明显不同时重调）**：

   ```
   W_min = ceil(链路带宽 B/ns × 空载读 RTT ns ÷ 每笔读字节)
   P ≈ 多核争用时希望每核停住的并发（本仓库 12，约 0.67·W_min）
   S ≥ W_min − P + 余量，保证 P + S ≥ W_min（本仓库 12+12=24 ≥ 18）
   ```

   P 不能小于 HA→链路分块的连续长度与前瞻深度所需（本仓库：小于 12 时顺序轮询会卡端口）。

4. **t1/t2/t3（只在 BDP 明显不同时重调）**：本仓库 t1=40 ≈ 2.2·W_min（约两个核把一条链路打满），t2 = 1.6·t1，t3 = 3.2·t1。按 `t1 ≈ 2.2·W_min` 缩放后取整。
   同时检查 `t3 × B_mon ≤ cnt_max`，否则把 `cnt` 加宽。

5. **gate、hold、lookahead**：不改（1 / 4 / 4）。

位宽：`inflight` 需能表示 P+S（24 → 5 bit）；`pool_used` 需能表示 S；`hold` 需能表示装载值。

---

## 6. 参考实现（C++17，不依赖任何仿真器，直接复制）

保存为目标仓库中的一个新头文件，例如 `srcfc_pcb.h`。只允许改 namespace。
与本仓库交付版（`include/TSrcfcPcb.h`）语义逐条相同，区别仅为：① 在途计数 `inflight` 由 `PcbCore` 自己持有（避免调用方弄错"加一之前/之后"）；② 预分频计数器在 `PcbCore` 内部；③ 等级用 `cnt ≥ t·B` 比较（B=8 时与 `cnt>>3` 等价）；④ 增加事务表 `TxnTable`。

```cpp
#pragma once
// srcfc_pcb: read-side source flow control for a shared die-to-die link.
//   DioMonitor : one per link, at the requester-side end. Owed read beats -> 2-bit level on read DAT CBusy.
//   PcbCore    : one per requester core. Private window P per link + shared pool S per core;
//                borrowing above P is allowed only while the link's gate is open (hold == 0).
//   TxnTable   : requester side, txn id -> (link, remaining DAT beats).
// No simulator dependency. All methods are O(links) or O(1).
#include <algorithm>
#include <array>
#include <cstdint>
#include <unordered_map>

namespace srcfc_pcb {

struct Params {
    bool enabled = false;        // master switch; false => integration hooks must do nothing
    uint32_t priv = 12;          // P: private in-flight reads per (core, link)
    uint32_t pool = 12;          // S: shared borrow slots per core
    uint32_t gate = 1;           // borrowing blocked once latched level >= gate
    uint32_t hold = 4;           // a busy beat loads hold[L] = hold; 0 => gate on latched level only
    uint32_t hold_div = 48;      // strobe period in requester cycles (= round(32 ns * f_GHz))
    uint32_t t1 = 40;            // owed read transactions for level 1
    uint32_t t2 = 64;            // level 2
    uint32_t t3 = 128;           // level 3
    uint32_t beats_per_txn = 8;  // B_mon: DAT beats of one read at the link monitor (fallback value)
    uint32_t cnt_max = 4095;     // saturating owed-beat counter (12 bit)
    uint32_t lookahead = 4;      // issue-queue lookahead depth (used by the integration, not here)
};

// Level for a link owing `owed_beats` beats. Equivalent to (owed >> 3) vs t1/t2/t3 when B == 8.
inline uint32_t level_of(const Params& p, uint32_t owed_beats) {
    const uint64_t b = p.beats_per_txn ? p.beats_per_txn : 1;
    const uint64_t o = owed_beats;
    if (o >= uint64_t(p.t3) * b) return 3;
    if (o >= uint64_t(p.t2) * b) return 2;
    if (o >= uint64_t(p.t1) * b) return 1;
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
    // E2 step 1: level to stamp into the read DAT beat leaving for the requester side (before the decrement).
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
struct Latch {
    uint32_t loads = 0;  // links whose hold was (re)loaded this cycle
    bool busy = false;   // some link latched level >= gate this cycle
};

template <uint32_t kLinks = 8>
class PcbCore {
   public:
    PcbCore() { cb_new_.fill(-1); }
    // Clears all state and installs parameters. Call once at construction / before every run.
    void reset(const Params& p) {
        *this = PcbCore();
        p_ = p;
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
    bool gate_open(uint32_t link) const { return p_.hold ? hold_[link] == 0 : cb_lv_[link] < p_.gate; }
    // ② admission test for one cross-link read to `link`. No side effect.
    bool can_issue(uint32_t link) const {
        return inflight_[link] < p_.priv || (pool_used_ < p_.pool && gate_open(link));
    }
    // ② the read was actually issued (call only after can_issue() returned true AND the request
    // really left the requester; if the downstream refuses it, do not call this).
    void on_issue(uint32_t link) {
        if (inflight_[link] >= p_.priv) ++pool_used_;  // borrow: decided on the value BEFORE ++
        ++inflight_[link];
    }
    // ③ one read DAT beat for a read on `link`, carrying CBusy `level`.
    void on_read_beat(uint32_t link, uint32_t level) {
        const int8_t lv = static_cast<int8_t>(std::min<uint32_t>(level, 3));
        if (lv > cb_new_[link]) cb_new_[link] = lv;
    }
    // ③ last beat of a read on `link`: release its slot.
    void on_release(uint32_t link) {
        if (inflight_[link] > p_.priv && pool_used_) --pool_used_;  // decided on the value BEFORE --
        if (inflight_[link]) --inflight_[link];
    }
    // ④ END of the requester cycle: registered latch, visible to the next cycle's issue.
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
    // Upper bound for a lookahead / scan window. Admission is can_issue(), not this.
    uint32_t window_limit() const { return p_.priv + p_.pool; }
    // Invariant: pool_used == sum over links of max(0, inflight - P). Must hold after every call.
    uint32_t derived_pool() const {
        uint32_t s = 0;
        for (uint32_t l = 0; l < kLinks; ++l)
            if (inflight_[l] > p_.priv) s += inflight_[l] - p_.priv;
        return s;
    }
    bool invariant_ok() const { return pool_used_ == derived_pool() && pool_used_ <= p_.pool; }

    uint32_t inflight(uint32_t link) const { return inflight_[link]; }
    uint32_t pool_used() const { return pool_used_; }
    uint32_t level(uint32_t link) const { return cb_lv_[link]; }
    uint32_t hold(uint32_t link) const { return hold_[link]; }

   private:
    Params p_{};
    uint64_t prescaler_ = 0;
    uint32_t pool_used_ = 0;
    std::array<uint32_t, kLinks> inflight_{};
    std::array<uint8_t, kLinks> cb_lv_{};
    std::array<int8_t, kLinks> cb_new_{};  // -1 = no beat this cycle
    std::array<uint8_t, kLinks> hold_{};
};

// Requester side: which link a read used and how many DAT beats are still expected (B_req).
class TxnTable {
   public:
    struct Beat {
        bool tracked = false;  // false: not a pcb-tracked read (write, local read, unknown id)
        uint32_t link = 0;
        bool last = false;     // this beat completes the read
    };
    void clear() { m_.clear(); }
    void add(uint64_t txn_id, uint32_t link, uint32_t beats) { m_[txn_id] = {link, beats ? beats : 1}; }
    Beat on_beat(uint64_t txn_id) {
        Beat b;
        auto it = m_.find(txn_id);
        if (it == m_.end()) return b;
        b.tracked = true;
        b.link = it->second.link;
        if (it->second.left) --it->second.left;
        if (it->second.left == 0) {
            b.last = true;
            m_.erase(it);
        }
        return b;
    }
    size_t size() const { return m_.size(); }

   private:
    struct Entry {
        uint32_t link;
        uint32_t left;
    };
    std::unordered_map<uint64_t, Entry> m_;
};

}  // namespace srcfc_pcb
```

---

## 7. 集成到目标 CA 模型

### 7.1 先回答这 9 个问题（写进 `PORT_LOG.md` 开头；任一答不出就停下报告）

| # | 问题 | 怎么找 | 本仓库的答案（只作参照） |
| --- | --- | --- | --- |
| Q1 | 读请求从请求方发出、"决定发不发"的代码在哪？ | 搜请求方端口/桥的发射函数、信用检查、`try_send`、`inject` | 参考模型：流量发生器 `issue()`；ESL：AIC 端口桥 `TBridge::preXfer()` 的 REQ 分支 |
| Q2 | 读请求在请求方被拒时，能否原样留在队列、下拍重试，且不消耗信用？ | 读发射函数的拒绝/重试路径 | 参考模型能；ESL 的单槽缓冲需要额外"槽占用即不再读入"的保护 |
| Q3 | 共享瓶颈链路在模型里是哪个对象？每条链路一个对象，还是一个对象管多条？ | 搜 D2D/die/link/bridge/mux | 参考：`Mux3dio` 管多条 `Link`；ESL：每链路一个 3DIO 桥 |
| Q4 | 读 REQ "确实"进入链路下行的那一点？ | 链路对象的入队/发送函数 | 参考：`pump_from` 中 `fifo.try_push` 成功后；ESL：3DIO 桥 `sendFlitOutFromNI` 的 REQ 分支、`chi_send_req` 之前 |
| Q5 | 读 DAT 从链路上行、"确实"被请求方一侧网络接收的那一点？被拒时怎么重试？ | 链路对象的出队/投递函数 | 参考：`pop_dat_up_lbw`，`try_send_dat` 成功才减；ESL：3DIO 桥 `storeFlitFromOutside` 的 DAT 分支 |
| Q6 | 一笔读在请求方地址 → 链路号怎么算？请求方与链路侧用的是同一套编号吗？ | 地址映射/路由表/HA→port 映射 | HA→链路分块映射；ESL：`getPortId(m_localDiePortId) − 0x50` |
| Q7 | DAT flit 上有没有 CBusy（或任何 ≥2 bit 可用字段）？链路侧→请求方这一段谁还会写它？ | 全仓 grep `cbusy`/`CBusy` 的所有写入点 | 有 `flit_cbusy`；该段无其他写入者（相关 `ejectCbusyEn`/`bufCbusyEn` 配置均关闭） |
| Q8 | 读请求的长度/拍数从哪里取？链路监测点与请求方的 DAT 拍宽各是多少？ | 请求 flit 的 size 字段；两侧 flit 宽度配置 | `flit_paid`=8；top die 64 B/拍 |
| Q9 | "core" 在模型里是显式对象吗？一个 core 有几个请求端口？请求方时钟频率？ | 拓扑/实例化代码 | 参考模型有 core（2 端口共享）；ESL 没有 core（每端口一个桥）；1.5 GHz |

### 7.2 状态挂在哪

- **DioMonitor**：每条共享链路一个，挂在链路对象上（一个对象管多条链路就用数组，索引 = 链路号）。只在链路的**请求方一端**计数；若链路两端都有请求方（对称 chiplet），每端一个 DioMonitor，各自只计"本端请求方发出的读"。
- **PcbCore**：
  - 首选：**每 core 一个**，该 core 的所有请求端口共享（这是验证过的 P=12/S=12 配置）。
  - 若模型没有 core 对象、无法在端口间共享：每端口一个，P、S 按端口数平分（2 端口 → 每端口 P=6、S=6）。实测 hotspot 比每 core 共享慢约 4%，可接受，但要在报告中写明。
  - **禁止**用跨实例的静态全局变量做共享（多次运行会残留状态）。共享对象必须由拥有这些端口的父对象持有，生命周期与它一致。
- **TxnTable**：与 PcbCore 同一位置（每 core 或每端口）。
- **Params**：构造时读一次（配置文件或环境变量），之后只读；`PcbCore::reset(params)` 装入。

### 7.3 六个钩子（目标模型中的落点用 Q1–Q9 的答案替换）

```
链路侧（每条链路，链路时钟）
  E1  读 REQ 确实下行：                 if (en && is_read(req)) dio[L].on_read_req(P, beats_mon(req));
  E2  读 DAT 一拍确实被上行接收：        if (en && is_read_dat(dat)) { dat.cbusy = dio[L].level(P);
                                                                      dat.cbusy_src = DIO;   // 若有该字段
                                                                      dio[L].on_read_dat(); }
      E2 被拒（重试）：                   什么都不做（若 stamp 写在 flit 上而 flit 要放回队列，恢复原 cbusy 或在重试时重新写）

请求方（每 core，请求方时钟；每拍严格按 R1 → R2 → R3 → R4）
  R1  拍首：                            if (en) core.begin_cycle();
  R2  对每个候选请求（含前瞻）：
         if (!en || !is_read(req) || !crosses_link(req))   → 原逻辑，不变
         L = link_of(req);
         if (!core.can_issue(L))                          → 本项不发（留在队列，不动信用），试前瞻下一项
         else 原逻辑发出；仅当确实发出成功后：core.on_issue(L); txn.add(req.id, L, beats_req(req));
  R3  对每拍收到的 DAT：
         b = txn.on_beat(dat.txn_id);    // 未被跟踪的事务 b.tracked = false，直接跳过
         if (b.tracked) { core.on_read_beat(b.link, dat.cbusy); if (b.last) core.on_release(b.link); }
  R4  拍末：                            if (en) { latch = core.end_cycle(); 诊断（§8）; }
```

关键实现约束：

1. **R2 的拒绝必须发生在任何副作用之前**：不消耗信用、不出队、不生成新请求、不改仲裁指针（如果原逻辑在"信用不足被拒"时也不改指针，就保持一致）。在信用已扣减之后再拒绝，会导致信用泄漏、慢性死锁。
2. **R2 的 `on_issue` 必须在请求确实发出之后**。如果原逻辑在 can_issue 之后还可能因信用不足失败，失败时不调用 `on_issue`、不加 `txn`。
3. **单槽缓冲的陷阱**：如果请求方端口用"单槽"暂存从设备读入的请求，被拒的请求占着槽时，**必须**阻止下一拍再读入新请求覆盖它（参考 ESL：槽非空就跳过读入）。否则被拒的读丢失、事务永不完成、最终死锁。
4. **E1/E2 的方向**：链路侧对象常同时有"从网络收"和"向网络发"两个函数。E1 是"请求从请求方一侧进入链路"，E2 是"数据从链路交给请求方一侧"。写反的症状：`cnt` 单调增长或恒 0。用 §9.2 的判据确认。
5. **E2 只对读数据**：若同一条上行通道也承载其他 DAT（例如对端发起的写数据），必须按 opcode 过滤；否则写场景会变化。
6. **R1 与 R4 必须每个请求方时钟拍都调用**，即使这一拍没有任何请求或数据。如果模型对空闲拍做跳跃（event skipping），要么禁用跳跃，要么在恢复时补调用 `begin_cycle()` 相应次数（hold 才会正确递减）。漏调 R1 → hold 不减 → 借用永久关闭（性能退化为静态 P，不死锁）。
7. **R3 的 `on_release` 必须在最后一拍**：最后一拍由 `TxnTable` 根据 `B_req` 判定。若目标模型已有"读完成"事件且确定在最后一拍，可直接在那里调用，但 `on_read_beat` 仍需每拍调用。

### 7.4 前瞻的集成伪代码

```
// 每个端口（或 core 共享队列）每拍最多发 1 个（或按原模型的发射宽度）
for e in 0 .. min(params.lookahead, queue.size()) - 1:
    req = queue[e]
    if en && is_read(req) && crosses_link(req) && !core.can_issue(link_of(req)): continue
    if !原模型的信用/流控允许(req): break        // 信用不足是端口级的，与队头保持原语义
    发出 req；queue.erase(e)；若是被跟踪的读：core.on_issue(L); txn.add(...)
    break
```

注意：同拍内若发出多个请求，每发一个都要调用 `on_issue`，后续的 `can_issue` 会看到更新后的 `inflight`/`pool_used`（这是参考实现的行为）。

### 7.5 CBusy 通路的检查（必做）

1. 全仓搜所有写 CBusy 字段的位置，逐个判断是否位于"链路请求方一端 → 请求方端口"这一段上。
2. 该段若有其他写入者且无法关闭：
   - 若 flit 有 CBusy 源标记字段：链路侧写入时置专用源值（本仓库用 `kCbusySrcDio = 2`，与已有 `NONE=0`、`NOC_RB=1` 区分），请求方只认该源值的等级，其他源当作 0。
   - 若没有：在 DAT flit 结构中新增 2 bit 字段 `pcb_level`（仿真模型中加字段即可，硬件上对应边带），两端读写这个字段，不碰 CBusy。
3. 若 DAT 在中途被拆分/合并（宽度转换），合并时取各拍等级的最大值，拆分时每个子拍复制等级。
4. 关闭开关时 E2 不写任何字段（逐位不变的前提）。

### 7.6 只作用于哪些请求

| 请求 | 是否经过 pcb |
| --- | --- |
| 跨共享链路的读（ReadNoSnp/ReadOnce/ReadShared 等返回数据的读） | **是** |
| 本地读（不经过该链路） | 否 |
| 写（WriteNoSnp/WriteUnique 等）及其数据 | 否 |
| 无数据返回的请求（CMO、Dataless）、snoop、DVM | 否 |
| 原子操作（有数据返回） | 默认否；如需纳入，E1/E2/R2/R3 必须同时纳入 |

---

## 8. 可观测项（必须实现）

每个 DioMonitor 与每个 PcbCore 在仿真结束时打印一行（关闭开关时**一行都不打印**）：

```
[srcfc_pcb] <实例名> role=Dio link=<L> owed_beats=<结束时 cnt> lv_hist=<n0>,<n1>,<n2>,<n3> owed_max=<..>
[srcfc_pcb] <实例名> role=Core first_busy_ns=<..> borrow_issues=<..> pool_max=<..> pool_mismatch=<..>
            released_txns=<..> txn_residual=<TxnTable 剩余项> closed_link_cycles=<..>
```

| 字段 | 定义 | 期望 |
| --- | --- | --- |
| `owed_beats` | 结束时 `cnt` | **必须 = 0** |
| `lv_hist` | E2 打出的各等级拍数 | hotspot 读中 level ≥1 明显非 0；单核读几乎全是 0 |
| `first_busy_ns` | 第一次 `end_cycle().busy` 为真的仿真时间（0 = 从未） | incast 几十 ns 量级（参考 45–73 ns）；单核读 0 或很晚 |
| `borrow_issues` | `on_issue` 时 `inflight ≥ P` 的次数 | 单核读 > 0（说明池在起作用） |
| `pool_mismatch` | 每拍末 `!invariant_ok()` 的次数 | **必须 = 0** |
| `txn_residual` | 结束时 `TxnTable::size()` | **必须 = 0** |
| `released_txns` | `on_release` 次数 | 所有 core 之和 = 跨链路读完成数 |
| `closed_link_cycles` | Σ 每拍 hold>0 的链路数 | 用于判断门控占比（均匀读不应接近 100%） |

---

## 9. 验收（按顺序，每步不过就停下修）

### 9.1 单测（§10）通过

### 9.2 方向与配平（打开开关，跑一个"单核读一个 HA"的小场景）

- 在 DioMonitor 中临时每 N 拍记录一次 `owed_beats`：曲线**必须上下波动**；单调增长或恒 0 = E1/E2 落点或方向错。
- 结束时 `owed_beats == 0`、`txn_residual == 0`、`pool_mismatch == 0`。
- 不要用"`owed_beats ≈ 在途笔数 × 8`"做判据：两侧拍宽可能不同，在途数也在变，单位正确时比值也未必接近 8。

### 9.3 关闭时逐位不变（最重要）

关闭开关跑一组读场景和写场景，与改动前的输出逐字段比较（makespan、总拍数、平均时延、带宽、所有统计文件）。**必须完全相同。** 不同则说明某个钩子没判 `enabled`，或 E2 无条件改写了 CBusy。

### 9.4 写路径不变

打开开关跑纯写场景：结果必须与关闭时**逐位相同**。

### 9.5 打开后的行为（与本仓库同口径的参考量级；拓扑不同时只看方向与量级）

| 场景 | 含义 | 对"无流控"的 makespan（本仓库） | 判据 |
| --- | --- | ---: | --- |
| HR2 | hotspot 读 f=0.5，6 个热点 | −44.1% | 必须明显下降 |
| HR1 | hotspot 读 f=0.25 | −24.2% | 下降 |
| UR | 均匀读 | −4.6% | 不显著变差（噪声约 ±8%） |
| F2 | 单核读单个 HA | 0%（静态 W12 为 +40.9%） | 不能变差 |
| F5 | 同 die 10 核均匀读 | −26.7% | 下降 |
| 写类 | UW/HW* | 与关闭逐位相同 | 逐位相同 |

实测 pcb 在所有 hotspot 读场景达到或超过静态 W12，并比 psw 快 0.8–2.1 个点；少核场景最差 +0.2%。

### 9.6 不变式（每个场景都看）

`pool_mismatch == 0`；所有 Dio `owed_beats == 0`；所有 Core `txn_residual == 0`；无死锁（完成数 = 期望数）；无信用泄漏断言。

---

## 10. 单测（复制到目标仓库，`-I` 指向 §6 头文件所在目录）

```cpp
// test_srcfc_pcb.cpp  —  build: c++ -std=c++17 -O2 -Wall -Wextra -Werror -I <dir> test_srcfc_pcb.cpp
#include <cstdio>
#include <random>
#include "srcfc_pcb.h"
using namespace srcfc_pcb;

static int g_checks = 0, g_fails = 0;
#define CHECK(c) do { ++g_checks; if (!(c)) { ++g_fails; std::fprintf(stderr, "FAIL %s:%d %s\n", __FILE__, __LINE__, #c); } } while (0)

static void test_level_of() {
    Params p;  // 40/64/128, B=8
    CHECK(level_of(p, 319) == 0); CHECK(level_of(p, 320) == 1); CHECK(level_of(p, 511) == 1);
    CHECK(level_of(p, 512) == 2); CHECK(level_of(p, 1023) == 2); CHECK(level_of(p, 1024) == 3);
    CHECK(level_of(p, 4095) == 3);
    for (uint32_t c = 0; c <= 4095; ++c) {  // equivalence with the (cnt >> 3) form when B == 8
        const uint32_t t = c >> 3;
        CHECK(level_of(p, c) == (t >= 128 ? 3u : t >= 64 ? 2u : t >= 40 ? 1u : 0u));
    }
    Params q; q.t1 = 2; q.t2 = 3; q.t3 = 4; q.beats_per_txn = 4;  // parameters are not hard-wired
    CHECK(level_of(q, 7) == 0); CHECK(level_of(q, 8) == 1); CHECK(level_of(q, 12) == 2); CHECK(level_of(q, 16) == 3);
}

static void test_dio() {
    Params p; DioMonitor d;
    d.on_read_dat(); CHECK(d.owed_beats() == 0);                 // no borrow below 0
    d.on_read_req(p, 8); CHECK(d.owed_beats() == 8);
    for (int i = 0; i < 8; ++i) d.on_read_dat();
    CHECK(d.owed_beats() == 0);                                  // paired add/remove returns to 0
    d.on_read_req(p, 4000); d.on_read_req(p, 200); CHECK(d.owed_beats() == 4095);  // saturates
    CHECK(d.level(p) == 3);
}

static Params defaults() { Params p; p.enabled = true; return p; }

static void test_private_and_pool() {
    PcbCore<8> c; c.reset(defaults());
    for (int i = 0; i < 12; ++i) { CHECK(c.can_issue(0)); c.on_issue(0); }
    CHECK(c.pool_used() == 0);                                   // first P are private
    CHECK(c.can_issue(0)); c.on_issue(0); CHECK(c.pool_used() == 1);  // 13th borrows
    for (int i = 0; i < 11; ++i) { CHECK(c.can_issue(0)); c.on_issue(0); }
    CHECK(c.inflight(0) == 24); CHECK(c.pool_used() == 12);
    CHECK(!c.can_issue(0));                                      // pool full
    for (int i = 0; i < 12; ++i) { CHECK(c.can_issue(1)); c.on_issue(1); }  // other link: private still OK
    CHECK(!c.can_issue(1));                                      // but cannot borrow: pool full
    CHECK(c.window_limit() == 24);
    CHECK(c.invariant_ok());
    c.on_release(0); CHECK(c.pool_used() == 11); CHECK(c.inflight(0) == 23);   // before=24 > P
    while (c.inflight(0) > 12) c.on_release(0);
    CHECK(c.pool_used() == 0);
    c.on_release(0); CHECK(c.pool_used() == 0); CHECK(c.inflight(0) == 11);    // before=12, not > P
    CHECK(c.invariant_ok());
}

static void test_registered_latch_and_hold_load() {
    PcbCore<8> c; c.reset(defaults());
    for (int i = 0; i < 12; ++i) c.on_issue(0);
    c.on_read_beat(0, 1);
    CHECK(c.hold(0) == 0); CHECK(c.can_issue(0));                // not visible before end_cycle
    Latch l = c.end_cycle();
    CHECK(l.busy); CHECK(l.loads == 1); CHECK(c.hold(0) == 4); CHECK(c.level(0) == 1);
    CHECK(!c.can_issue(0));                                      // borrow blocked at inflight == P
    c.on_read_beat(0, 0); l = c.end_cycle();
    CHECK(!l.busy); CHECK(c.hold(0) == 4); CHECK(c.level(0) == 0);  // level 0 does not clear hold
    l = c.end_cycle(); CHECK(!l.busy); CHECK(l.loads == 0);       // no beat: nothing changes
    c.on_release(0); CHECK(c.can_issue(0));                      // private slot still usable
}

static void test_same_cycle_max() {
    PcbCore<8> c; c.reset(defaults());
    c.on_read_beat(2, 0); c.on_read_beat(2, 3); c.on_read_beat(2, 1); c.on_read_beat(2, 7);
    Latch l = c.end_cycle();
    CHECK(c.level(2) == 3); CHECK(l.loads == 1); CHECK(c.hold(2) == 4);
}

static void test_hold_phase() {
    PcbCore<8> c; c.reset(defaults());   // hold=4, hold_div=48
    c.on_read_beat(0, 2); c.end_cycle(); CHECK(c.hold(0) == 4);
    int open_at = -1, fires = 0;
    for (int i = 0; i < 400 && open_at < 0; ++i) {
        const bool f = c.begin_cycle();
        if (f) { ++fires; CHECK(i == 47 || i == 95 || i == 143 || i == 191); }
        else CHECK(i != 47 && i != 95 && i != 143 && i != 191);
        if (c.gate_open(0)) open_at = i;
    }
    CHECK(open_at == 191); CHECK(fires == 4);   // 4 strobes x 48 cycles
}

static void test_hold_zero_gates_on_level() {
    Params p = defaults(); p.hold = 0;
    PcbCore<8> c; c.reset(p);
    for (int i = 0; i < 12; ++i) c.on_issue(0);
    CHECK(c.can_issue(0));
    c.on_read_beat(0, 1); c.end_cycle(); CHECK(!c.can_issue(0)); CHECK(c.hold(0) == 0);
    c.on_read_beat(0, 0); c.end_cycle(); CHECK(c.can_issue(0));
    CHECK(!c.begin_cycle());                                     // no strobe when hold == 0
}

static void test_gate_two() {
    Params p = defaults(); p.gate = 2;
    PcbCore<8> c; c.reset(p);
    for (int i = 0; i < 12; ++i) c.on_issue(0);
    c.on_read_beat(0, 1); Latch l = c.end_cycle(); CHECK(!l.busy); CHECK(c.can_issue(0));
    c.on_read_beat(0, 2); l = c.end_cycle(); CHECK(l.busy); CHECK(!c.can_issue(0));
}

static void test_reset_keeps_params() {
    Params p = defaults(); p.priv = 6; p.pool = 6;
    PcbCore<8> c; c.reset(p);
    for (int i = 0; i < 6; ++i) c.on_issue(3);
    c.on_issue(3); CHECK(c.pool_used() == 1);
    c.reset(p); CHECK(c.pool_used() == 0); CHECK(c.inflight(3) == 0); CHECK(c.params().priv == 6);
    CHECK(c.window_limit() == 12);
}

static void test_txn_table() {
    TxnTable t;
    t.add(7, 5, 8);
    for (int i = 0; i < 7; ++i) { auto b = t.on_beat(7); CHECK(b.tracked); CHECK(b.link == 5); CHECK(!b.last); }
    auto b = t.on_beat(7); CHECK(b.tracked); CHECK(b.last); CHECK(t.size() == 0);
    b = t.on_beat(7); CHECK(!b.tracked);                         // unknown / finished id
}

static void test_random_invariant() {
    Params p = defaults(); p.hold_div = 1;   // with 48 the gate would stay closed and never exercise borrowing
    PcbCore<8> c; c.reset(p);
    std::mt19937 rng(0x5EED1234u);
    uint64_t borrows = 0;
    for (int step = 0; step < 20000; ++step) {
        c.begin_cycle();
        for (int k = 0; k < 3; ++k) {
            const uint32_t L = rng() % 8;
            if (c.can_issue(L)) { if (c.inflight(L) >= p.priv) ++borrows; c.on_issue(L); }
        }
        for (int k = 0; k < 3; ++k) {
            const uint32_t L = rng() % 8;
            if (rng() % 4 == 0) c.on_read_beat(L, rng() % 4);
            if (c.inflight(L) && rng() % 2) c.on_release(L);
        }
        c.end_cycle();
        CHECK(c.invariant_ok());
        CHECK(c.pool_used() <= p.pool);
        for (uint32_t L = 0; L < 8; ++L) CHECK(c.inflight(L) <= p.priv + p.pool);
    }
    CHECK(borrows > 0);
}

int main() {
    test_level_of(); test_dio(); test_private_and_pool(); test_registered_latch_and_hold_load();
    test_same_cycle_max(); test_hold_phase(); test_hold_zero_gates_on_level(); test_gate_two();
    test_reset_keeps_params(); test_txn_table(); test_random_invariant();
    if (g_fails) { std::fprintf(stderr, "%d of %d check(s) failed\n", g_fails, g_checks); return 1; }
    std::printf("ok (%d checks)\n", g_checks);
    return 0;
}
```

期望输出：`ok (<N> checks)`，返回码 0。

---

## 11. 排查表

| 现象 | 最可能原因 | 查什么 |
| --- | --- | --- |
| 打开开关完全没效果（结果 = 关闭） | ① E2 没写等级；② E2 在"被拒/重试"时也递减，`cnt` 恒 0；③ 中途有模块把 CBusy 清零；④ R2 没接上 | §4.1、§7.5；看 `lv_hist` 是否全 0 |
| `owed_beats` 结束非 0 | E1/E2 不配对：被丢弃的 REQ 也加了；`B_mon` 与实际拍数不符；E2 只覆盖了部分 DAT | §5.2 第 2 条、§7.3 |
| `owed_beats` 单调增长 | E2 落点/方向错（放在了"网络→链路"方向） | §7.3 约束 4 |
| `first_busy_ns` 一直 0（hotspot 下） | 等级恒 0：B 取错（太大）、阈值单位被当成拍数、或 E2 没写 | §4.1、§5.2 |
| `txn_residual > 0`、最终死锁 | 被拒的请求被单槽覆盖丢失；`B_req` 与实际拍数不符；R3 只在部分端口接上 | §7.3 约束 3、§5.2 |
| 慢慢卡死、信用越来越少 | 拒绝发生在信用扣减之后 | §7.3 约束 1 |
| `pool_mismatch ≠ 0` | 绕过 `PcbCore` 直接改了 inflight；或 `on_issue` 在发射失败时也被调用 | §6、§7.3 约束 2 |
| 门永远关、单核读也变慢 | R1 没有每拍调用（空闲拍跳过）；`hold_div` 换算错 | §7.3 约束 6、§5.2 第 1 条 |
| 写场景结果变了 | 写也走了 R2；或 E2 没按 opcode 过滤 | §7.6 |
| 关闭时结果变了 | 某钩子没判 `enabled`；E2 无条件写 CBusy；新增字段改变了 flit 大小/序列化 | §9.3 |
| 单核/少核读明显变慢 | P+S < W_min；没有前瞻；PcbCore 按端口拆分后 P/S 没按比例分 | §5.2 第 3 条、§4.4 |
| 均匀读下门控占比接近 100% | 阈值太低或 hold 太长（以 ns 计 > 128 ns） | §5.2 第 1、4 条 |

---

## 12. 禁止事项（常见跑偏）

- 禁止把等级做成"每笔读一个标记、逐笔判定"——它是**链路级**共享状态。
- 禁止用链路 FIFO 占用代替欠拍计数。
- 禁止让请求方直接读取链路侧计数器（跨模块偷看）；两侧只通过 DAT 上的 2 bit 等级耦合。
- 禁止在门关闭时把窗口压到 P 以下，或"收到忙就永久关闭"。
- 禁止在 hold 期间因为收到 level 0 就提前清 hold。
- 禁止在拍内立即生效等级（必须拍末锁存）。
- 禁止在信用扣减之后才做准入拒绝；禁止拒绝时丢弃或重新生成请求。
- 禁止改动写路径、snoop、已有的任何流控/拥塞控制。
- 禁止为了让结果"好看"调参数；先让 §9.6 的不变式全部成立，再按 §5.2 的物理含义换算参数。

---

## 13. 已否决的替代方案（不要"改进"回去）

| 方案 | 结果 | 否决原因 |
| --- | --- | --- |
| 静态窗口 W=4/6/8/12 + 前瞻 | W 小：incast 好但均匀读、F5 崩（W=4 UR +95%）；W=12：单核单 HA +40.9% | 静态值无法两全 |
| psw：epoch 完成计数 + Little 比较 + 2 epoch 滞回 | 检测 256 ns；HR2 −42.9%（比静态 W12 还差） | 太慢 |
| lbw：每链路自适应窗口（level 0 +1、2 −1、3 −2，范围 [2,24]） | incast/少核都好，但 F5 只 −14.2% | 初始窗口满载，等第一拍高等级回来时已堆积 |
| pcb 无 hold（只看最近等级） | F5 −17.8% | 排队一散就被突发借满 |
| hold 64 / 256 ns | F5 −18.3% / −20.2% | 太短压不住突发；太长链路吃不满 |
| 阈值抬高 64/96/160、96/128/192 | incast 与 F5 都降 | 检测太晚 |
| 用 Mux FIFO 占用打标记 | hotspot −6.2%，均匀读 +16.3% | FIFO 太浅，信号太晚太弱 |
| 去掉前瞻 | F1 +11.7% | 一条忙链路拖住整个 core |

---

## 14. 证据边界与开放项

- 全部结论来自周期级仿真（1 bottom + 6 top die，8 场景每格 3 个种子、少核 2 个种子），无 RTL；面积为寄存器位代理。
- HBM 延迟建模为 0，空载 RTT 109.5 ns 是下界；真实 HBM 延迟下 W_min 变大，P+S 可能需要 > 24（按 §5.2 换算）。
- HA→链路为 12 笔一块的分块映射；真实地址交织下 P、t1/t2/t3 需按 §5.2 重调。
- 均匀读批次间噪声约 ±8%，小于此的差异不作判断（用同种子配对比较）。

---

## 15. 交付报告模板（实现完成后填写）

```
## srcfc_pcb 实现报告
- 目标模型/分支/构建与运行入口：
- Q1..Q9 的答案（每条一行，带 文件:函数）：
- 新增文件：
- 修改点（E1、E2、R1、R2、R3、R4、前瞻 各一行：文件:函数，做了什么）：
- PcbCore 粒度：每 core 共享 / 每端口（P、S 取值及理由）：
- 链路编号来源（请求方与链路侧是否同一映射）：
- CBusy 通路：其他写入者检查结果；是否用源标记或新增字段：
- 参数（含 hold_div 换算、B_mon、B_req、P/S/t1-t3 是否重调及依据）：
- §10 单测：命令与输出
- §9.2 方向与配平：owed_beats 曲线描述、结束值
- §9.3 关闭逐位不变：比较方式与结果
- §9.4 写路径不变：结果
- §9.5 场景结果表（场景 / 关闭 / 打开 / makespan 变化 / first_busy_ns）
- §9.6 不变式：pool_mismatch、owed_beats、txn_residual、死锁
- 未实现项（如前瞻）与原因：
- 停下来过的问题与结论：
```
