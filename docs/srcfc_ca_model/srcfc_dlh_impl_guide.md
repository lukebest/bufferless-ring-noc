# srcfc_dlh 实现指导文档：双环路解耦 + 读写分治的速率-窗口混合流控架构

> **版本**：v1.0（2026-12-08）
> **面向读者**：在内部工作电脑 **cycle-accurate ESL 仿真器**（含原生 Ring/NoC 以及周期精确的 `3DIO`、`COC`、`HHA`、`L2Buffer`、`AICore` 等模块；**注意：内部仿真器不存在 `dfw` / `pcb` 等外部原型方案，本方案直接基于原生模块从零集成**）中落地本架构的 **编码 Agent**。
> **文档性质**：**完全自包含**——不依赖访问外部 Google Doc 或其他外部仓库即可完成勘察、集成、单测与分阶段验证。文中的 C++17 参考实现（§6）与 12 项单元测试（§10）已用 `g++` 和 `clang++`（`-std=c++17 -Wall -Wextra -Werror -O2`）编译并全部通过。

---

## 0. 给实现 Agent 的阅读与工作规则（必读）

> [!IMPORTANT]
> 本指南专为自动编码 Agent 设计，请严格遵守以下 8 条铁律，**不得跳过、改写或“顺手优化”**：

1. **先勘察、后写码。** 按顺序通读 §1–§4 后，必须先执行 §5 的 Pre-Flight 代码勘察，把 **Q1–Q18** 的答案和目标仓库真实文件/行号写入工作目录下的 `PORT_LOG.md`。**任何一条找不到落点或存在协议/字段矛盾时，立即停下报告，禁止猜测或自造目标模型不存在的 API。**
2. **必须逐字遵守“必须 / 禁止”约束。** 标 **必须** 的规则不可省略；标 **禁止** 的反模式一律不做。
3. **主开关默认关闭，关闭即逐位不变。** 全部新逻辑受 `Params::enabled` 控制（默认 `false`，可通过环境变量 `SRCFC_DLH_EN=1` 或配置项打开）。当 `enabled == false` 时，模型输出、flit 顺序、仿真周期与日志必须与修改前 **逐位相同（bit-exact）**。
4. **直接复制 §6 的 `srcfc_dlh.h`，禁止重写或“优化”算法细节。** 允许修改的只有：头文件存放路径、命名空间包装、配置读取方式。文中 Q8.8 定点数、位掩码、`CBusy[2]` 保留逻辑、`AllowRetry=0` 放行规则与 `CompDBIDResp` 延迟释放规则均经过单测验证，禁止擅自改写。
5. **严禁使用浮点算术做流控状态计算。** §6 全部采用整数 / Q8.8 定点数，避免跨平台/跨编译器浮点舍入差异破坏逐周期确定性。
6. **必须确保关闭 Ring 原生 NI 令牌桶流控（`flowCtrl_En`）。** 目标仓库 Ring 配置（如 `Network_parameter*.csv_Req`）通常默认 `flowCtrl_En=false`；若任一通道打开了它，在开启 `srcfc_dlh` 时 **必须** 将其置为 `false`，禁止两套源端限流叠加导致双向吞吐塌陷。
7. **严格按 Stage 0 → Stage 5 分阶段集成并验证。** 每完成一个 Stage，必须跑通对应检查和不变式（`check_invariants() == 0`）才能进入下一 Stage。禁止一次性把 4 层全部改完再编译运行。
8. **完成后必须按 §12 模板填写交付报告**，所有数值与命令输出必须来自真实编译与仿真运行结果，禁止臆造。

---

## 1. 背景、核心洞察与目标仿真器模块映射

### 1.1 为什么 Multi-Bufferless Ring NoC 必须采用双环路解耦 + 读写分治

在“Top Die + Bottom Die 3D 堆叠、采用 AMBA CHI 协议（忽略 Snoop）、片内为 Bufferless Ring、带宽瓶颈位于 3DIO 垂直链路”的架构中，传统单一流控机制必然失效，原因来自四条第一性原理结论：

1. **跨环桥弹跳放大（Bounce Amplification）**：
   Bufferless Ring 环内零缓存。当跨环桥 / 3DIO 入口 FIFO 满时，到达该桥的 flit 只能被拒绝并绕环一周重试。设环节点数为 $N$、首跳均值 $H_0$、接纳概率 $p \in (0, 1]$，每次失败额外消耗 $N$ 跳，平均跳数放大倍数为：
   $$A = 1 + \frac{N}{H_0} \cdot \frac{1 - p}{p}$$
   例如 8 节点双向环（$H_0 = 2$）在 $p = 0.5$ 时跳数放大 **5.0 倍**（有效容量跌至 20%），$p = 0.2$ 时放大 **17.0 倍**（有效容量跌至 5.9%），同时引发动态功耗反超有缓存网络、活锁/注入饥饿与多微片死锁。
2. **控制环路延迟稳定性约束（Headroom Stability）**：
   设瓶颈处最大聚合注入速率为 $\lambda_{\max}$、服务速率为 $\mu$、闭环反馈延迟为 $D_{\text{loop}}$、触发水位之上的剩余缓冲为 $B_{\text{headroom}}$，必须满足：
   $$(\lambda_{\max} - \mu) \cdot D_{\text{loop}} \le B_{\text{headroom}}$$
   纯带内反馈（如纯 `CBusy`）的 $D_{\text{loop}}$ 绑定后端访存 RTT（HBM 场景可达 180–260 周期），在突发期必然冲垮 3DIO 浅缓冲。
3. **L2 Buffer 与 HBM 的巨大 BDP 失配**：
   按 Little 定律（$\text{BDP} = \text{BW} \times \text{RTT}$），L2 Buffer（典型 RTT ≈ 40 cyc）与 HBM（典型 RTT ≈ 200–260 cyc）所需在途窗口相差 **5×–6.5×**。单一静态信用窗口要么在 HBM 下严重欠载，要么在 L2 下触发海量弹跳；同时两者共享同一请求方队列时，HBM 长尾会挤占 L2 信用造成 **跨介质队头阻塞（HoL Blocking）**。
4. **CHI 读/写路径的物理非对称性**：
   - **读（`ReadNoSnp` / `ReadOnce`）**：短包 REQ 下行一般不堵，危机在返程的 **不可重试（Non-retryable）`CompData`** 冲爆 Bot→Top 3DIO RX DAT FIFO；且在 HBM 高 RTT 下，如果仅观测 RX DAT 队列事后报警，会滞后整个 RTT 导致锯齿欠载，因此必须引入 **3DIO 桥端前馈式 Read-REQ 速率预估**。
   - **写（`WriteNoSnp` / `WriteNoSnpPtl`）**：危机在正向 Top→Bot 3DIO TX DAT 的 **不可重试 `NCBWrData`**；但写协议天然存在 **`DBIDResp` / `CompDBIDResp` 握手通行证**，可在 3DIO Bridge 的 RSP 返程路径上实施低成本门控节流。

因此，需要实施 **四层协同的“速率-窗口混合流控架构（`srcfc_dlh`）”**：
- **Layer 1（快速内环）**：3DIO 前馈 Read-DAT 预估 + RX/TX FIFO 水位 → 极窄 4-bit Top-Die 侧带广播 → RN 读写独立 AIMD 令牌桶（守住 3DIO 物理带宽边界）。
- **Layer 2（慢速外环）**：内存/缓存端 + 3DIO 融合增强的 CHI `CBusy[2:0]`（含 bit[2] 多源竞争位） → RN 按 `L2_RD / HBM_RD / L2_WR / HBM_WR` 四域隔离的自适应窗口（匹配异构介质 BDP）。
- **Layer 3（写路径专属阀门）**：3DIO Bridge `DBIDResp / CompDBIDResp` 门控阀（约束未发 `NCBWrData` 总量）。
- **Layer 4（双层活性与正确性保底）**：CHI `RetryAck / PCrdGrant` 紧急泄压 + HiRD 式 Ring 注入保底 & 桥端防弹跳 1-slot 预留。

---

### 1.2 概念到目标仿真器（ESL）模块映射表

目标内部 ESL 仿真器包含原生 Ring/NoC（`TMultiRing` / `TCsHighWay` / `TNetworkInterface` / `TBridge`）以及周期精确的 `3DIO`、`COC`、`HHA`、`L2Buffer`、`AICore`（不存在 `dfw` / `pcb` 等任何既有源端流控底座）。对照关系如下：

| 架构概念 | 职责 | 目标 ESL 仿真器对应模块 / 文件线索 |
|---|---|---|
| **RN（请求方）** | 源端流控执行者：四域窗口、双令牌桶、前瞻队列 | `AICore`（或与 AIC 相连的 `TBridge` / `ChiWrap`；位于 `SoC` Top Die `AIC` 侧） |
| **Top Ring NoC** | Top Die 无缓存环形网络、传输 `SB_RD/SB_WR` 与 HiRD 信号 | `esl/MODEL/Ring/`（`TMultiRing.cpp`、`TCsHighWay.cpp`、`TNetworkInterface.cpp`、`TBridge.cpp`） |
| **COC（L1.5 缓冲）** | Top Die 缓存/聚合模块，位于 AIC 与 3DIO 之间 | `esl/MODEL/TOP_DIE/COALESCE_BUFFER/src/CoalesceBuf.cpp` |
| **3DIO Bridge** | Top↔Bot 垂直桥接，带宽窄口，部署前馈预估、CBusy 融合、DBID 阀门、Slot 预留 | `esl/MODEL/3DIO/src/3Dio.cpp`（及其对接 Top/Bot Ring 的 `TBridge` / `CHIPort`） |
| **Bottom Ring NoC** | Bottom Die 无缓存多环网络 | `esl/MODEL/Ring/`（Bottom Die 实例化的 `TMultiRing`） |
| **HHA / L2Buf / HBM** | Bottom Die 完成方（产生后端 `CBusy_mem[2:0]`） | `esl/MODEL/MATA/hha_core.cpp`、`esl/MODEL/L2Buffer/src/TL2Buf.cpp`、HBM/DMC |
| **CHI Flit 字段** | 承载 `CBusy[2:0]`、`AllowRetry`、`Opcode`、`Size/Paid`、`TxnID`、`DBID` | `esl/MODEL/chi_interface/include/chi_common.h`（`CHIReqInfo` / `CHIRspInfo` / `CHIDatInfo`） |

---

## 2. 四层协同架构总览

```
=========================== TOP DIE (AI_TOP_DIE, 2.5 GHz / AIC 1.5 GHz) ===========================
  ┌───────────────────────────────────────────────────────────────────────────────────────────────┐
  │ RN / AIC 请求方 (每核 / 每 RN 一套 RnHybridCtrl + Lookahead Issue Queue)                        │
  │   • 发射前门控：can_issue(is_write, link, domain ∈ {L2_RD, HBM_RD, L2_WR, HBM_WR}, beats)     │
  │   • Layer 1 双令牌桶：RD_Bucket[L], WR_Bucket[L]（纯 Q8.8 定点 AIMD）                          │
  │   • Layer 2 四域窗口：Win_L2_RD, Win_HBM_RD, Win_L2_WR, Win_HBM_WR                            │
  │   • Layer 4c 旁路/退款：AllowRetry=0 无条件放行；RetryAck 立即退还窗口额度                       │
  └───────────────┬─────────────────────────────────────────────────────────▲─────────────────────┘
                  │ REQ / NCBWrData                                         │ CompData / RSP (含 CBusy[2:0])
                  ▼                                                         │
  ┌─────────────────────────────────────────────────────────────────────────┴─────────────────────┐
  │ Top Ring NoC (TCsHighWay + TNetworkInterface + TBridge)                                       │
  │   • Layer 4a HiRD Injection Guard：每环每方向 1-bit 饥饿暂停（不把流控拦截计入饥饿！）            │
  │   • Ring CBusy 合并：必须保留 CBusy[2] (multi-RN 位)，仅对 bits[1:0] 取 max！                    │
  └───────────────┬─────────────────────────────────────────────────────────▲─────────────────────┘
                  │ (若经过 COC：透传 CBusy[2:0]；本地命中不经过 3DIO)            │
                  ▼                                                         │
  ┌─────────────────────────────────────────────────────────────────────────┴─────────────────────┐
  │ 3DIO Bridge Top 侧 (DioBridgeCtrl，每条 3DIO 链路一个实例)                                      │
  │   ◄════════ 4-bit Top-Die 侧带广播线：SB_RD[1:0] + SB_WR[1:0] (延迟 4~8 cyc) ════════► 至 RN  │
  │   • Layer 1 读前馈：on_read_req_down → EWMA 16-cyc 滑动窗预估 → max(RX_DAT 水位, FF 等级)      │
  │   • Layer 1 写反馈：wr_eff_occ = TX_DAT_FIFO 占用 + pending_dbid_beats → SB_WR[1:0]            │
  │   • Layer 2 CBusy 融合：CBusy_out = max(CBusy_mem[1:0], CBusy_dio) | (multi_mem || multi_dio)<<2│
  │   • Layer 3 DBID 门控阀：独立 dbid_pacing_q；Comp/PCrdGrant 旁路直通！                          │
  │   • Layer 4b TransferSlotReservation：对绕环弹跳 >= th 的不可重试 flit 预留最后 1 个 FIFO 槽位  │
  └───────────────┬─────────────────────────────────────────────────────────▲─────────────────────┘
                  │ 3DIO 垂直链路 (带宽瓶颈，例如 128 B/cyc @2.5 GHz 或模型配置值)                  │
==================▼=========================================================│======================
=========================== BOTTOM DIE (AI_BOTTOM_DIE, 1.8 GHz) ============│======================
  ┌───────────────┴─────────────────────────────────────────────────────────┴─────────────────────┐
  │ Bottom Ring NoC ◄──► HHA (hha_core) / L2Buf (TL2Buf) / DMC-HBM                                │
  │   • MemCbusyTracker：统计后端队列水位 (0..3) + 多 RN 滑窗标志 bit[2] → 写入 RSP/DAT CBusy[2:0]  │
  │   • Bottom Ring：对桥接/3DIO 出口同样可开启 HiRD Transfer/Injection Guard；保持 CBusy[2] 不丢   │
  └───────────────────────────────────────────────────────────────────────────────────────────────┘
```

**物理连线与开销边界**：
- **3DIO 垂直引脚**：**0 新增垂直引脚**（外环完全复用 CHI 既有的 3-bit `CBusy[2:0]`）。
- **Top Die 侧带**：仅每条活跃 3DIO 链路 **4-bit 侧带**（`SB_RD[1:0]`、`SB_WR[1:0]`）+ 每环每方向 **1-bit HiRD 节流线**。**禁止**让 Bottom Die 通过侧带线直连 Top Die RN，也不得让 RN 直接偷窥 3DIO/HHA 的内部私有队列变量。

---

## 3. 逐层微架构、边界规则与逐拍时序

### 3.1 Layer 1：快速内环（Fast Inner Loop）

**目标**：消除跨 3DIO 瞬态微突发与弹跳放大，同时根治 HBM 长延迟下的“事后反馈锯齿欠载”。

1. **3DIO 读前馈预估器（Feedforward Read-DAT EWMA Estimator）**：
   - **采样点**：每当一笔读请求 **确实** 进入 Top→Bot 3DIO TX REQ（即发送成功、未被阻塞/丢弃）时，调用 `DioBridgeCtrl::on_read_req_down(beats, src_rn_id)`。其中 `beats = bytes_to_beats(req_bytes, flit_bytes)`（64 B = 1 beat，256 B = 4 beats，512 B = 8 beats）。
   - **EWMA 更新**：每 3DIO 周期 `tick_bridge()` 执行一次定点指数加权移动平均：
     $$\text{ewma}_{t} = \text{ewma}_{t-1} - (\text{ewma}_{t-1} \gg S) + (\text{ff\_rd\_cycle\_beats} \ll 8)$$
     默认 $S = \text{ewma\_shift} = 4$（16 周期时间常数）。将其与缩比后的链路物理带宽 $(\text{link\_bw\_q8} \ll S)$ 按百分比阈值比较：
     - $\ge 110\%$ → `ff_lvl = 3`
     - $\ge 95\%$ → `ff_lvl = 2`
     - $\ge 50\%$ → `ff_lvl = 1`
     - 否则 `0`
   - **合并反馈**：$\text{sb\_rd\_raw} = \max(\text{queue\_occ\_to\_level}(\text{rx\_dat\_occ}, \text{rx\_dat\_cap}),\ \text{ff\_lvl})$。因此即使在 HBM 200 周期 RTT 初期 `rx_dat_occ == 0`，只要读请求速率触及警戒线，前馈预估器也会在 0 拍内抬高 `sb_rd_raw`。
2. **3DIO 写侧带电平**：
   - 计算等效在途写占用 `wr_eff_occ = tx_dat_occ + pending_dbid_beats`，与 `tx_dat_cap`（若未知则用 `tx_dat_safe_limit_beats`）比较得出 2-bit `sb_wr_raw`。
3. **侧带流水线延迟（Sideband Delay Line）**：
   - `sb_rd_raw` 和 `sb_wr_raw` 经长度为 `sideband_delay_cycles`（典型 4–8 拍）的环形移位数组输出为 `sb_rd()` / `sb_wr()`，禁止零延迟“穿墙”偷看。
4. **跨时钟域读取规则（重要）**：
   - 3DIO Bridge（如 2.5 GHz）与 AIC/RN（如 1.5 GHz）处于不同时钟域。
   - **必须** 让 RN 在自身时钟周期调用 `tick_rn(sb_rd_arr, sb_wr_arr)` 时，仅读取各 3DIO Bridge 当前**已锁存输出**的 `sb_rd()` / `sb_wr()`。绝对不允许 RN 跨时钟调用 `tick_bridge()`。
5. **RN 读写独立 AIMD 令牌桶（Q8.8 定点）**：
   - 每个 `(RN, link)` 维护独立的 `rd_bkt[link]` 与 `wr_bkt[link]`，桶上限 `bucket_cap_beats`（**必须** $\ge \text{max\_req\_beats}$，否则最大请求永远攒不够令牌！）。
   - 每 RN 周期补充 `rate_q8`（饱和于 `bucket_cap_beats << 8`）。
   - 每 `aimd_interval`（默认 4）周期按最新可见的 `sb` 等级调整 `rate_q8`：
     - `sb == 0`：快加性增 `rate_q8 += add_fast_q8`（+32，即 +0.125 beat/cyc）
     - `sb == 1`：慢加性增 `rate_q8 += add_slow_q8`（+4，即 +1/64 beat/cyc）
     - `sb == 2`：轻度乘性减 `rate_q8 -= max(1, rate_q8 >> 3)`（×7/8）
     - `sb == 3`：重度乘性减 `rate_q8 -= max(1, rate_q8 >> 2)`（×3/4）
     - 钳位于 `[rate_min_q8, rate_max_q8]`（默认下限 `16` = 1/16 beat/cyc，防止停摆）。
6. **多 3DIO 链路场景（例如 DV200 每 Top Die 8 条 3DIO）**：
   - 若请求按地址静态/动态映射至 3DIO 链路 $L \in [0, 7]$，则传入对应链路的 `link` 索引，分别查 `rd_bkt[L]` / `wr_bkt[L]` 与 `sb_rd[L]` / `sb_wr[L]`。
   - 若目标系统是单 3DIO 链路原型，固定传 `link = 0`。

---

### 3.2 Layer 2：慢速外环（Slow Outer Loop）

**目标**：用 3-bit `CBusy[2:0]` 匹配 L2 与 HBM 的异构 BDP，隔离域间队头阻塞，且避免单 RN 独占被误限流。

1. **后端 `CBusy[2:0]` 编码规范**：
   - `CBusy[1:0]`（2-bit 拥塞等级）：队列占用率 `<25% → 0`、`[25%, 50%) → 1`、`[50%, 75%) → 2`、`>=75% → 3`。
   - `CBusy[2]`（1-bit 多源竞争标志 `multi_rn`）：`MemCbusyTracker` 在滑动窗口 `multi_rn_window_cycles`（默认 32 拍）内观测到 $\ge 2$ 个不同 `src_rn_id` 访问本节点时置 `1`，否则为 `0`。
2. **3DIO 桥端 CBusy 融合**：
   - 读返程 DAT / 写返程 RSP 离开 3DIO 向上行发送时，桥端调用 `fuse_read_dat_cbusy` / `fuse_write_rsp_cbusy`：
     $$\text{CBusy}_{\text{out}}[1:0] = \max(\text{CBusy}_{\text{mem}}[1:0],\ \text{CBusy}_{\text{dio}}), \quad \text{CBusy}_{\text{out}}[2] = \text{CBusy}_{\text{mem}}[2] \lor \text{multi\_dio}$$
3. **Ring NoC `CBusy` 合并补丁（极其关键的陷阱！）**：
   - 检查目标仓库 `esl/MODEL/Ring/src/TCsHighWay.cpp`、`TNetworkInterface.cpp` 与 `TNetworkInterfaceRbrg.cpp`，原有 Ring 代码在抬高 `flit_cbusy` 时直接写了 `flit->Datflit->flit_cbusy = tgtNI->m_ejectCbusy`（或 `bufCbusy`）。
   - **必须** 改为调用 `srcfc_dlh::cbusy_ring_merge(cur_cbusy, ring_lvl)`！否则如果 Ring 局部拥塞（通常 `ejectCbusyEn=false` 为 0，但一旦开启）把 `flit_cbusy` 写成 `3`（二进制 `011`），就会把上游传来的 `bit[2] (multi_rn)` 覆盖清零，导致外环缩窗失效！
   - 若经由 COC 转发，**必须** 确认 COC 对透传的 RSP/DAT 保留 `flit_cbusy` 原值不被覆盖为 0。
4. **RN 端四域隔离与两种分类模式**：
   - 四域：`L2_RD`、`HBM_RD`、`L2_WR`、`HBM_WR`，各自维护独立的 `inflight_beats` 与 `[win_min, win_max]` 自适应窗口 `win_limit`。
   - **分类模式一（`DomainMode::AddrDecode`，推荐默认）**：若请求方能从地址/目的 ID（如 DV200 `DAW` 解码、地址高位或配置表）区分 L2/COC 与 HBM，或目标系统 L2 与 HBM 地址段可识别，直接用 `AddrDecode`。
   - **分类模式二（`DomainMode::FeedbackPredict`，用于 L2 对请求方完全透明的缓存结构）**：若请求方发请求时不知道会命中 L2 还是穿透到 HBM（例如 HHA 内部的 3.75 MiB L2 Cache），将 `domain_mode` 设为 `FeedbackPredict`。
     - 发射时：`classify()` 根据每链路上一次读返回的 `is_hbm_hint` 预测归属 `L2` 还是 `HBM`（复位默认 `false` = L2，或由 `predict_reset_hbm` 配置）。
     - **核心不变式**：`TxnRecord` 在 `on_issue()` 时就把选定的 `dom` 记死在 `txns_[txn_id]` 中；即使在途期间 `hbm_pred_[link]` 发生翻转，完成时仍 **必须** 从 `rec.dom` 退还 `inflight_beats`，绝不会产生“借 A 还 B”的窗口泄漏！
5. **外环窗口更新与死锁兜底**：
   - 仅统计**完成事务**（读为所有 beat 收齐时取全包 `worst_cbusy`；写为 `Comp` 到达且全部 `NCBWrData` 发送完成时取 `worst_cbusy`）。
   - 每满 `cbusy_sample_window`（默认 16）笔完成事务评估一次：
     - 若 `(lv == 3 && multi_rn)` 占比 $\ge 25\%$ → 缩窗 $\max(\text{win\_min},\ \text{win\_limit} - \max(\text{step\_down\_min}, \text{win\_limit} \gg 2))$；
     - 否则若 `lv >= 2` 占比 $\ge 50\%$ → 保持不变（瞄准 ~75% 利用率）；
     - 否则若 `lv <= 1` 占比 $\ge 50\%$ → 线性增窗 $\min(\text{win\_max}, \text{win\_limit} + \text{win\_step\_up})$。
   - **反死锁兜底**：在 `can_issue()` 中，若该域 `inflight_beats == 0`，即使请求 `beats > win_limit` 也无条件放行（且 `sanitize()` 保证 `win_min >= max_req_beats`）。
6. **发射队列前瞻（Lookahead）防队头阻塞**：
   - 若 RN 侧有一个多事务发射队列，队头事务因为所在域窗口满（例如 `HBM_RD` 满）被 `can_issue() == false` 挡住时，允许向前扫描至多 `lookahead`（建议 8–16）项，跳过被挡事务去发射可发的其他域（例如 `L2_RD`）或另一链路的请求（注意：同地址读写保序仍需由核内 MSHR/hazard 表保证）。

---

### 3.3 Layer 3：写路径专属 `DBIDResp` 门控阀（DBID Pacing Valve）

**目标**：在不阻塞写数据排空、零死锁风险的前提下，将 Top Ring 上不可重试 `NCBWrData` 的弹跳压至近零。

1. **为什么不能直接阻塞整个 Bot→Top RSP FIFO**：
   - Bot→Top RSP 通道不仅承载 `DBIDResp` / `CompDBIDResp`，还承载 **`Comp`** 和 **`PCrdGrant`**！
   - 如果把 `DBIDResp` 堵在共享 RSP FIFO 队头，会导致后面已经完成写操作的 `Comp` 和紧急释放的 `PCrdGrant` 全部被卡死，直接诱发协议死锁！
2. **正确的硬件与仿真器结构（双队列分流）**：
   - 3DIO Bot→Top 收到 RSP flit 时检查 `opcode`：
     - **`DBIDResp` 或 `CompDBIDResp`**：送入独立旁路队列 `DbidPacingValve`（调用 `DioBridgeCtrl::enqueue_dbid_rsp`）。
     - **其他 RSP（`Comp`、`PCrdGrant`、`RetryAck` 等）**：走常规直通 RSP 队列，**永远不被 DBID 阀门阻塞**！
   - 放行判定：`try_pop_dbid_grant(tx_dat_occ, out_payload_id)` 按目标 RN 轮询公平挑出队中条目，当：
     $$(\text{pending\_dbid\_beats} + \text{tx\_dat\_occ} + \text{entry.beats} \le \text{tx\_dat\_safe\_limit\_beats}) \ \lor \ (\text{pending\_dbid\_beats} == 0 \land \text{tx\_dat\_occ} == 0)$$
     时放行一条 `DBIDResp`/`CompDBIDResp`，并累加 `pending_dbid_beats += entry.beats`。
   - 释放计数：每当 1 个 64 B `NCBWrData` beat 进入（或发出）Top→Bot 3DIO TX DAT，调用 `on_write_dat_beat_sent()` 使 `pending_dbid_beats -= 1`。
3. **`CompDBIDResp` 在 RN 端的致命陷阱**：
   - 对于合并响应 `CompDBIDResp`（同时携带 `Comp` 和 `DBID` 语义），Bottom Die 在尚未收到 `NCBWrData` 时就发回了 `CompDBIDResp`。
   - 若 RN 在收到 `CompDBIDResp` 时直接释放写窗口，就会导致写数据还没开始发、窗口却已经空了！
   - `srcfc_dlh.h` 已正确处理：RN 只有在 **`comp_seen == true && wr_beats_left == 0`** 时才释放写事务的窗口计数与 `TxnRecord`。集成时必须在 `NCBWrData` 每次发送到 NoC 时调用 `on_write_dat_beat_sent(txn_id)`，在收到 `DBIDResp` / `Comp` / `CompDBIDResp` 时调用 `on_write_rsp(txn_id, is_comp, is_dbid, cbusy)`。
4. **若存在 COC 位于 AIC 与 3DIO 之间**：
   - 若写请求直接穿过 COC（bypass / miss），`DBIDResp` 门控位于 3DIO Bridge，COC 只需正常转发即可；如果 COC 自己作为写完成方回 `CompDBIDResp`（不跨 3DIO），不经过 3DIO 阀门，天然不受限制。

---

### 3.4 Layer 4：双层正确性保底与现有 Ring 机制的冲突处理

1. **CHI `RetryAck / PCrdGrant` 紧急泄压阀（Layer 4c）**：
   - 正常工况下由前 3 层压制并发，尽量不触发 Retry；但在极端同 Bank 热点下若目标端仍发出 `RetryAck`：
     - **RN 收到 `RetryAck`**：立即调用 `rn_ctrl.on_retry_ack(txn_id)`，退还该笔事务占用的窗口额度（避免重试等待 `PCrdGrant` 期间死占窗口）。
     - **RN 凭 `PCrdGrant` 重发（`AllowRetry == 0`）**：`can_issue(..., allow_retry=false)` 与 `on_issue(..., allow_retry=false)` **必须** 无条件绕过所有令牌桶与外环窗口，绝不能再次拦截已获准重发的请求，否则造成协议死锁！
2. **HiRD 式反饥饿保障（Layer 4a & 4b）**：
   - **Injection Guarantee (`HirdRingGuard`)**：在 Ring 注入点 `TCsHighWay::tryLocalToWay` 运行。只有当“本地有候选 flit（`has_cand=true`）、本周期未成功入环（`injected=false`）、且 **不是** 被源端流控/令牌桶拦截（`fc_blocked=false`）”时，才累加饥饿计数器！达到 `hird_inject_th`（如 64 拍）后置位 `starving_mask`，仅允许轮询胜出的饥饿节点注入，其余节点暂停注入以排空环槽。
   - **Transfer Guarantee (`TransferSlotReservation`)**：在 3DIO Bridge / 跨环桥的 Ring 出口 `TNetworkInterface::pushFlitToOut` / `TCsHighWay::tryWayToLocal` 运行。当某个到达目的端的 flit 连续弹出失败 `eject_failed_times >= hird_transfer_th`（如 4 次）时，在目的端缓冲预留最后 1 个空槽专供该 `flit_id` 使用，直到它成功弹出。
3. **与目标仓库现有 Ring 机制的兼容规则（必须核对！）**：
   - **与 Ring 原生 `m_flowCtrlEn` 的关系**：`srcfc_dlh` 打开时，**必须确保关闭** `TCsHighWay` / `TNetworkInterfaceBase` 原有的 `m_flowCtrlEn`（`flowCtrl_En=false`）。
   - **与 `e-tag` (`TReserveState`) 的关系**：目标仓库的 `TCsHighWay.cpp` 与 `TNetworkInterfaceBase.cpp` 已实现基于 `TReserveState` 的 `e-tag`（`dest_port_tagged` / `m_maxReserveSlots`）。**禁止** 同时对同一个 `outputBuf` 启用 `e-tag` 预留和 `TransferSlotReservation` 双重抢槽，否则会互相锁死最后槽位！若目标端口已开启 `e-tag`（检查 `port_*.toml` 的 `etagEn` 等配置），设 `hird_transfer_en = false` 或复用既有 `e-tag`；仅在 `e-tag` 未启用或已禁用时打开 `hird_transfer_en = true`。
   - **与 `L1/L2 swap`（`m_l1SwapState` / `m_l2SwapState`）的关系**：`HirdRingGuard::should_throttle()` 在节点处于 `L1/L2 swap` 强制排空状态时应放行（与原有 `m_flowCtrlEn` 在 swap 时放行的逻辑一致），避免破坏 swap 状态机。
   - **与 `CBusy` 的关系**：`ejectCbusyEn` / `bufCbusyEn` 在启用本方案时，若开启则必须走 `cbusy_ring_merge()`，严禁覆盖 `CBusy[2]`。

---

### 3.5 周期精确时序对齐表（匹配 ESL `work_phase / preXfer / xfer_phase`）

下表定义各个周期精确模块在每个仿真周期内的调用顺序，确保无同拍读后写竞争与零周期穿墙：

| 阶段 | 模块 | 动作 |
|---|---|---|
| 1. 域时钟开始 | **RN / AIC** | 调用 `rn_ctrl.tick_rn(sb_rd_latched, sb_wr_latched)`，补充令牌并按 `aimd_interval` 更新速率。 |
| 2. 域时钟开始 | **Mem / HHA / L2Buf** | 调用 `mem_tracker.tick()` 更新滑窗计数。 |
| 3. 请求发射 | **RN / AIC** | 检查 `rn_ctrl.can_issue(...)`（可前瞻）；发射成功调 `rn_ctrl.on_issue(...)`。写数据拍发出调 `on_write_dat_beat_sent(txn_id)`。 |
| 4. Ring `work_phase` | **Ring (`TCsHighWay`)** | 执行 `tryWayToLocal`（合并 `cbusy_ring_merge`；检查 `TransferSlotReservation`）、`tryLocalToWay`（检查 `HirdRingGuard::should_throttle` 并更新 `on_inject_cycle`）。 |
| 5. 3DIO 入口/发送 | **3DIO Bridge** | Read REQ 下行调 `on_read_req_down`；Write REQ 下行调 `on_write_req_down`；Write DAT 发出调 `on_write_dat_beat_sent`；DBID 返回入 `enqueue_dbid_rsp`，出队调 `try_pop_dbid_grant`。 |
| 6. 3DIO `tick` 末 | **3DIO Bridge** | 调用 `dio_ctrl.tick_bridge(rx_dat_occ, rx_dat_cap, tx_dat_occ, tx_dat_cap)`，更新 EWMA 并推进侧带延迟线（下一拍对 RN 可见）。 |
| 7. 返程融合与接收 | **3DIO → Ring → RN** | Read DAT / Write RSP 离开 3DIO 时调 `fuse_read_dat_cbusy` / `fuse_write_rsp_cbusy`；到达 RN 时调 `on_read_dat_beat` / `on_write_rsp` / `on_retry_ack`。 |

---

## 4. 参数表与跨拓扑换算

### 4.1 典型配置参数对照表

| 参数 | Google Doc 8-RN 原型参考 | DV200-like ESL 默认推荐 (`srcfc_dlh.h`) | 含义与约束 |
|---|---:|---:|---|
| `flit_bytes` | 64 | 64 | CHI DAT 单拍字节数（512-bit = 64 B） |
| `max_req_beats` | 1 (64B) / 8 (512B) | 8 (兼容 64–512 B) | 单笔最大请求拍数 |
| `ewma_shift` | 4 (16 cyc) | 4 (16 cyc) | 前馈 EWMA 窗长 $2^S$ 周期 |
| `link_bw_beats_per_cyc_q8` | 256 (1.0 CL/cyc) | 512 (2.0 beats/cyc) | 单条 3DIO 链路物理带宽（Q8.8 定点） |
| `ff_healthy/warn/crit_pct` | 50 / 95 / 110 | 50 / 95 / 110 | 前馈触发水位（占链路带宽百分比） |
| `sideband_delay_cycles` | 4 ~ 8 | 4 | Top-Die 侧带传播延迟（周期） |
| `bucket_cap_beats` | 4 (1 CL) ~ 16 | 16 | **必须** $\ge \text{max\_req\_beats}$ |
| `rate_init_q8 / rate_max_q8` | 256 (1.0) | 512 (2.0) | 与 `link_bw_beats_per_cyc_q8` 同量级 |
| `rate_min_q8` | 16 (1/16) | 16 (1/16) | 防饿死最低令牌速率（Q8.8） |
| `win_min[0..3]` | 4 ~ 8 | 16, 16, 16, 16 | **必须** $\ge \text{max\_req\_beats}$ |
| `win_init[0..3]` (`L2_RD, HBM_RD, L2_WR, HBM_WR`) | 12, 32, 12, 32 | 32, 64, 32, 64 | 按各域初始 BDP 估计设定 |
| `win_max[0..3]` | 16, 48, 16, 48 | 64, 192, 64, 192 | 覆盖高并发/单核满 BDP 上限 |
| `cbusy_sample_window` | 16 | 16 | 每域完成 N 笔后评估缩/保/扩窗 |
| `tx_dat_safe_limit_beats` | 16 ~ 20 | 16 | `pending_dbid_beats + tx_dat_occ` 安全上限 |
| `hird_inject_th / transfer_th` | 64 / 4 | 64 / 4 | HiRD 注入饥饿阈值 / 弹跳槽预留阈值 |

### 4.2 迁移换算公式（按顺序计算）

当目标仿真器频率、链路带宽或桥 FIFO 深度不同时，按以下 4 步换算：
1. **链路带宽定点数**：
   $$\text{link\_bw\_beats\_per\_cyc\_q8} = \text{round}\left(\frac{\text{3DIO 单向峰值带宽 (B/ns)}}{\text{3DIO 频率 (GHz)} \times 64} \times 256\right)$$
   - 若 3DIO 为 128 B/cycle（2 subchannels × 64 B/cyc @ 2.5 GHz，以目标仓库 `3Dio.cfg` / `3Dio.cpp` 为准），则 $\text{BW} = 2.0\text{ beats/cyc} \implies 512$；
   - 若原型配置为 1 CL/cycle（64 B/cyc），则 $\text{BW} = 1.0\text{ beat/cyc} \implies 256$。
2. **DBID 安全上限 `tx_dat_safe_limit_beats`**：
   设 Top→Bot 3DIO TX DAT 路径有效缓冲深度为 $D_{\text{tx}}$（例如 `p_top_tx_dat_buffer_size + p_dat_pipe_size`），加上 `sideband_delay` 可容忍突发，取：
   $$\text{tx\_dat\_safe\_limit\_beats} = \max(\text{max\_req\_beats},\ D_{\text{tx}} + 4)$$
   如果发现 HBM 写场景带宽吃不满且几乎无弹跳，可适当增大至 $D_{\text{tx}} + 8$。
3. **四域窗口边界 `win_init / win_max`**：
   $$\text{BDP}_{\text{beats}} = \text{ceil}\left(\frac{\text{链路带宽 (B/ns)} \times \text{RTT (ns)}}{64}\right)$$
   - `win_max[L2_*]` ≈ $\min(\text{单 RN BDP}_{L2} \times 2,\ 64)$；
   - `win_max[HBM_*]` ≈ $\text{单 RN BDP}_{HBM} \times 1.2$（如 $200\text{ ns} \times 1.0\text{ beat/ns} \approx 200$ 拍，单核有 8 条链路则每核总池可放宽到 192 拍，保证单核压满单链路）。
   - **硬约束**：`win_min[d] >= max_req_beats` 恒成立（`Params::sanitize()` 已强制兜底）。
4. **Ring 原生 NI 流控关闭检查**：
   在运行配置中确认 `flowCtrl_En = false`（top/bottom 全部通道）。

---

## 5. Pre-Flight 代码勘察清单（Q1–Q18）

**在修改任何目标仓库源码前**，运行下面类似搜索命令，逐条回答 **Q1–Q18** 并记录到目标仓库根目录的 `PORT_LOG.md`（包含精确的 `文件路径:行号`）。若任一项不存在或无法确定，**停止并上报**。

```bash
# 建议勘察命令（在内部仿真器仓库根目录执行）
rg -n "flit_cbusy|flit_paid|flit_opcode|allow_retry|AllowRetry|flit_dbid|flit_size" esl/MODEL/chi_interface/
rg -n "tryWayToLocal|tryLocalToWay|m_flowCtrlEn|m_ejectCbusy|m_l1SwapState|eject_failed_times" esl/MODEL/Ring/
rg -n "recvChiFlit|sendChiFlit|getCbusyStatus|p_max_credit2NOC|DBID|CompDBID" esl/MODEL/3DIO/
rg -n "flit_cbusy|DBID|CompDBID" esl/MODEL/TOP_DIE/COALESCE_BUFFER/ esl/MODEL/MATA/ esl/MODEL/L2Buffer/
```

| 编号 | 必须查明的事实 | STOP 条件（若满足则停下报告） |
|---|---|---|
| **Q1** | **CHI Flit 字段命名**：`CHIReqInfo / CHIRspInfo / CHIDatInfo` 中 `cbusy`、`cbusy_src`、`srcid`、`tgtid`、`txnid`、`dbid`、`opcode`、`addr`、请求大小（`flit_size` 或 `flit_paid` 或固定值）、`allow_retry`（若有）的精确成员名与位宽。 | `flit_cbusy` 不存在或不足 3 bit。 |
| **Q2** | **Opcode 枚举值**：`ReadNoSnp`、`ReadOnce`、`ReadShared`、`WriteNoSnp`、`WriteNoSnpPtl`、`DBIDResp`、`Comp`、`CompDBIDResp`、`RetryAck`、`PCrdGrant`、`CompData`、`NCBWrData` 的精确枚举名。 | 无法区分读写请求或无法区分 `DBIDResp` / `Comp` / `CompDBIDResp`。 |
| **Q3** | **RN / AIC 请求发射队列位置**：AIC（或测试注入器/ChiWrap）在何处决定本周期发射哪笔请求？是否有发射 FIFO 可做 lookahead？最大请求字节数是多少（64 / 256 / 512 B）？ | 找不到请求发射与接收完成（`CompData` / `Comp` / `RetryAck`）的配对函数。 |
| **Q4** | **RN 到 3DIO Link 的映射函数**：已知 `addr`（或 `tgtid`），RN 如何唯一确定该请求会经过 Top Die 哪一条 3DIO 链路（`link_idx` $\in [0, 7]$）？ | 找不到静态/确定性的地址或端口到 3DIO 链路的映射关系。 |
| **Q5** | **L2 vs HBM 判断方式**：在 RN 发射时刻，L2（或 COC）与 HBM 是否能通过地址高位 / DAW / Target ID 区分（`AddrDecode`），还是共用统一地址空间由后端动态命中（需切到 `FeedbackPredict`）？ | 既无地址区分又在后端返回包中无法区分 L2 命中与 HBM 访存。 |
| **Q6** | **3DIO 实例化与单向/双向拓扑**：`3Dio` 模块是按“每条链路 1 个实例”还是“全局 1 个管理实例含 96 条链路数组”？其 Top 侧 ID（如 `0..7` 或 `0x50..0x57`）如何获取？ | 无法在 `3Dio` 模块内区分每条物理链路的 TX/RX 端口与缓冲占用。 |
| **Q7** | **3DIO 读请求下行确认点（E1）**：`3Dio` 中哪里代表“读 REQ **确实** 被 Top→Bot 3DIO TX 接收/发射（非阻塞/重试）”？ | 找不到不会重复触发的读 REQ 下行确认点。 |
| **Q8** | **3DIO RX DAT / TX DAT 队列占用与容量**：如何实时读取 Bot→Top RX DAT 队列与 Top→Bot TX DAT 队列的当前 `occ` 和 `cap`？ | 无法获取 3DIO 内部 DAT 缓冲的占用量与容量。 |
| **Q9** | **3DIO 写 `DBIDResp` 下行/上行拦截点**：`3Dio` 的 Bot→Top RSP 通路在何处转发 `DBIDResp`/`CompDBIDResp`？能否在此将 `DBIDResp/CompDBIDResp` 分流到 `DbidPacingValve`，而让 `Comp`/`PCrdGrant` 直接走原队列？ | RSP 所有子通道强制绑定在不可拆分的外部硬件端口后方且无法分流。 |
| **Q10** | **3DIO 写数据 beat 计点**：Top→Bot 3DIO 在何处接收/发出每 1 拍 `NCBWrData`？ | 找不到 `NCBWrData` 单拍通过 3DIO 的回调点。 |
| **Q11** | **COC 是否在路径上及行为**：Top Die AIC 发出的跨 3DIO 请求是否必经 `COC`（`TCoalesceBuf`）？`COC` 转发跨 3DIO 请求/返回数据时，是否会修改或清零 `flit_cbusy` / `flit_txnid` / `flit_dbid`？ | `COC` 会无条件清零 `flit_cbusy` 且无法找到改写处。 |
| **Q12** | **HHA / L2Buf / HBM 后端 `CBusy` 产生点**：`hha_core.cpp`、`TL2Buf.cpp` 或 DMC 在构建返回 `CompData` / `DBIDResp` / `Comp` 时，如何获取队列占用并写入 `flit_cbusy`？ | 找不到后端返回包构造处。 |
| **Q13** | **Ring NoC `CBusy` 修改点**：在 `TCsHighWay.cpp`、`TNetworkInterface.cpp`、`TNetworkInterfaceRbrg.cpp` 中搜索所有赋值 `flit_cbusy` 的行，确认哪几处会覆盖整个整数。 | — |
| **Q14** | **Ring NoC 注入点与饥饿计数位置**：确认 `TCsHighWay::tryLocalToWay` 中如何判定候选存在、成功注入、及是否被原有 `m_flowCtrlEn` 阻塞；如何与 `L1/L2 swap` 交互。 | — |
| **Q15** | **Ring NoC 弹出失败与 `e-tag` 配置**：确认 `TCsHighWay::tryWayToLocal` / `TNetworkInterface::pushFlitToOut` 中是否已启用 `e-tag`（`TReserveState` / `maxReserveSlots`）以及 `eject_failed_times` 是否递增。 | 若启用 `e-tag` 必须确认是否禁用 `hird_transfer_en`。 |
| **Q16** | **Ring 原生 NI 流控开关位置**：确认 `Network_parameter*.csv*` 和 `soc_md.cfg` 中 `flowCtrl_En` 和 `global_flow_control_en` 当前值。 | — |
| **Q17** | **时钟域与调度循环**：确认 `AIC`、`Top Ring`、`COC`、`3DIO`、`Bottom Ring`、`HHA/L2Buf` 的 `work_phase` / `xfer_phase` 调度器顺序与周期比。 | — |
| **Q18** | **基线测试命令与比对工具**：确认一个可在 1 分钟内跑完的最小冒烟负载（如单/多核 af01 缩减版）及输出指标校验方法。 | 无法运行基线仿真做 `enabled=false` 逐位对比。 |

---

## 6. 参考实现（C++17，零依赖，直接复制）

将以下内容原封不动保存为目标仓库中的 `srcfc_dlh.h`（例如 `esl/MODEL/chi_interface/include/srcfc_dlh.h` 或公共 include 目录）：

```cpp
#pragma once
// srcfc_dlh: Dual-Loop Decoupled + Read/Write Split Rate-Window Hybrid Flow Control.
//
// Four-layer architecture for 3D-stacked CHI (snoopless) Bufferless Ring NoC with 3DIO bottleneck:
//   Layer 1 (Fast Inner Loop):
//     - DioBridgeCtrl: Feedforward Read-DAT EWMA estimator + RX/TX DAT FIFO levels -> 4-bit
//       top-die sideband (SB_RD[1:0], SB_WR[1:0]) via pipeline delay line.
//     - RnHybridCtrl: Per-link independent RD and WR AIMD token buckets (pure Q8.8 fixed-point).
//   Layer 2 (Slow Outer Loop):
//     - MemCbusyTracker + DioBridgeCtrl: 3-bit CHI CBusy[2:0] (bits[1:0] level, bit[2] multi-RN).
//     - RnHybridCtrl: 4-domain isolated adaptive windows (L2_RD, HBM_RD, L2_WR, HBM_WR).
//   Layer 3 (Write DBID Pacing Valve):
//     - DbidPacingValve: gates DBIDResp/CompDBIDResp forwarding at 3DIO Bridge based on
//       pending_dbid_beats + tx_dat_occ vs tx_dat_safe_limit_beats, with round-robin RN fairness.
//   Layer 4 (Safety Floor):
//     - CHI RetryAck/PCrdGrant window refund & AllowRetry=0 bypass.
//     - HirdRingGuard: HiRD Injection Guarantee (1-bit per-direction starvation throttle).
//     - TransferSlotReservation: HiRD Transfer Guarantee (1-slot reservation at bridge/NI).
//
// Zero simulator dependencies. Pure C++17 integer / Q8.8 fixed-point arithmetic.

#include <algorithm>
#include <array>
#include <cstdint>
#include <cstdlib>
#include <deque>
#include <unordered_map>

namespace srcfc_dlh {

// ============================================================================
// Constants & Bitwise Helpers
// ============================================================================
inline constexpr uint32_t kRateShift = 8;
inline constexpr uint32_t kRateOne = 1u << kRateShift;  // 256 = 1.0 beat/cycle in Q8.8
inline constexpr uint32_t kMaxSidebandDelay = 16;

// Pack 2-bit congestion level (0..3) and 1-bit multi-RN flag into CHI CBusy[2:0].
inline uint8_t cbusy_pack(uint8_t lvl2, bool multi_rn) {
    return static_cast<uint8_t>((lvl2 & 0x3u) | (multi_rn ? 0x4u : 0x0u));
}

inline uint8_t cbusy_level(uint32_t cb) {
    return static_cast<uint8_t>(cb & 0x3u);
}

inline bool cbusy_multi(uint32_t cb) {
    return ((cb >> 2) & 0x1u) != 0;
}

// Fuse backend memory CBusy[2:0] with 3DIO bridge level & multi-RN flag.
inline uint32_t cbusy_fuse(uint32_t cb_mem, uint8_t dio_lvl, bool dio_multi) {
    const uint8_t lv = std::max<uint8_t>(cbusy_level(cb_mem), static_cast<uint8_t>(dio_lvl & 0x3u));
    const bool multi = cbusy_multi(cb_mem) || dio_multi;
    return static_cast<uint32_t>(cbusy_pack(lv, multi));
}

// Safe Ring NoC CBusy merge: compares ring_lvl against bits[1:0] ONLY and preserves bit[2] (multi-RN).
inline uint32_t cbusy_ring_merge(uint32_t cur_flit_cbusy, uint32_t ring_lvl) {
    const uint8_t cur_lv = cbusy_level(cur_flit_cbusy);
    const uint8_t r_lv = static_cast<uint8_t>(std::min<uint32_t>(ring_lvl, 3u));
    const uint8_t merged_lv = std::max(cur_lv, r_lv);
    return static_cast<uint32_t>(cbusy_pack(merged_lv, cbusy_multi(cur_flit_cbusy)));
}

// Convert queue occupancy to 2-bit level: <25% -> 0, [25%,50%) -> 1, [50%,75%) -> 2, >=75% -> 3.
inline uint8_t queue_occ_to_level(uint32_t occ, uint32_t cap) {
    if (cap == 0) return 0;
    const uint64_t o4 = uint64_t(occ) * 4ull;
    if (o4 >= uint64_t(cap) * 3ull) return 3;
    if (o4 >= uint64_t(cap) * 2ull) return 2;
    if (o4 >= uint64_t(cap) * 1ull) return 1;
    return 0;
}

inline uint32_t bytes_to_beats(uint32_t bytes, uint32_t flit_bytes = 64) {
    if (flit_bytes == 0) flit_bytes = 64;
    const uint32_t b = (bytes + flit_bytes - 1u) / flit_bytes;
    return b == 0 ? 1u : b;
}

// ============================================================================
// Configuration Parameters
// ============================================================================
enum class DomainMode : uint8_t {
    AddrDecode = 0,       // Decode L2 vs HBM directly from address/home-target
    FeedbackPredict = 1,  // Transparent L2 cache: predict per-link via returning DAT/RSP hint
};

enum class Domain : uint8_t {
    L2_RD = 0,
    HBM_RD = 1,
    L2_WR = 2,
    HBM_WR = 3,
    Count = 4,
};

struct Params {
    // Master and per-layer enables
    bool enabled = false;           // Master switch; false => bit-exact bypass
    bool inner_loop_en = true;      // Layer 1: EWMA feedforward + sideband + token buckets
    bool outer_loop_en = true;      // Layer 2: CBusy[2:0] + 4-domain adaptive windows
    bool dbid_pacing_en = true;     // Layer 3: Bridge DBIDResp gating valve
    bool hird_inject_en = true;     // Layer 4a: HiRD injection starvation guard
    bool hird_transfer_en = true;   // Layer 4b: HiRD transfer bounce slot reservation
    bool retry_valve_en = true;     // Layer 4c: RetryAck window refund & AllowRetry=0 bypass

    // Geometry / granularity
    uint32_t flit_bytes = 64;
    uint32_t max_req_beats = 8;

    // Layer 1: Fast Inner Loop (3DIO Bridge + Sideband + AIMD Token Bucket)
    uint32_t ewma_shift = 4;                  // 2^4 = 16-cycle EWMA time constant
    uint32_t link_bw_beats_per_cyc_q8 = 512;  // Q8.8: 512 = 2.0 beats/cyc (DV200 128B/cyc @2.5GHz); 256 = 1.0 beat/cyc
    uint32_t ff_healthy_pct = 50;             // EWMA >= 50% BW -> ff_lvl >= 1
    uint32_t ff_warn_pct = 95;                // EWMA >= 95% BW -> ff_lvl >= 2
    uint32_t ff_crit_pct = 110;               // EWMA >= 110% BW -> ff_lvl == 3
    uint32_t sideband_delay_cycles = 4;       // Top-die sideband broadcast latency (cycles, <= 16)

    uint32_t bucket_cap_beats = 16;           // Must be >= max_req_beats
    uint32_t rate_init_q8 = 512;              // Initial refill rate (Q8.8)
    uint32_t rate_max_q8 = 512;               // Max refill rate (Q8.8)
    uint32_t rate_min_q8 = 16;                // Min refill rate floor (16 = 1/16 beat/cycle)
    uint32_t aimd_interval = 4;               // Cycles between AIMD rate updates
    uint32_t add_fast_q8 = 32;                // SB == 0: +0.125 beat/cyc per aimd_interval
    uint32_t add_slow_q8 = 4;                 // SB == 1: +1/64 beat/cyc per aimd_interval
    uint32_t mul_mild_shift = 3;              // SB == 2: rate -= (rate >> 3) -> x7/8
    uint32_t mul_hard_shift = 2;              // SB == 3: rate -= (rate >> 2) -> x3/4

    // Layer 2: Slow Outer Loop (CBusy[2:0] + 4-Domain Adaptive Windows in 64B beats)
    DomainMode domain_mode = DomainMode::AddrDecode;
    bool predict_reset_hbm = false;           // Initial predictor state if FeedbackPredict is used
    std::array<uint32_t, 4> win_min = {16, 16, 16, 16};     // {L2_RD, HBM_RD, L2_WR, HBM_WR}
    std::array<uint32_t, 4> win_init = {32, 64, 32, 64};    // Initial windows (beats)
    std::array<uint32_t, 4> win_max = {64, 192, 64, 192};   // Max windows (beats)
    uint32_t cbusy_sample_window = 16;        // Completed txns per domain before adjusting window
    uint32_t shrink_pct = 25;                 // >=25% (lv3 && multi_rn) -> shrink
    uint32_t hold_pct = 50;                   // >=50% lv2 (or >=25% lv3+lv2) -> hold
    uint32_t grow_pct = 50;                   // >=50% (lv0 || lv1) -> grow
    uint32_t win_step_up = 4;                 // Linear grow step (beats)
    uint32_t win_step_down_min = 4;           // Minimum shrink step (beats)
    uint32_t win_shrink_shift = 2;            // Shrink by max(win_step_down_min, win >> 2)
    uint32_t multi_rn_window_cycles = 32;     // Window for detecting >=2 active RNs

    // Layer 3: Write DBID Pacing Valve
    uint32_t dbid_q_cap = 32;                 // Max queued DBIDResp/CompDBIDResp entries per bridge
    uint32_t tx_dat_safe_limit_beats = 16;    // pending_dbid_beats + tx_dat_occ + req_beats <= limit
    uint32_t default_wr_beats = 4;            // Fallback beats if write REQ beat record missing

    // Layer 4: HiRD Anti-Starvation
    uint32_t hird_inject_th = 64;             // Cycles of failed injection before global throttle
    uint32_t hird_transfer_th = 4;            // Bridge eject failures before reserving 1 slot

    void sanitize() {
        if (flit_bytes == 0) flit_bytes = 64;
        if (max_req_beats == 0) max_req_beats = 1;
        if (ewma_shift > 10) ewma_shift = 10;
        if (sideband_delay_cycles > kMaxSidebandDelay) sideband_delay_cycles = kMaxSidebandDelay;
        if (bucket_cap_beats < max_req_beats) bucket_cap_beats = max_req_beats;
        if (rate_min_q8 == 0) rate_min_q8 = 1;
        if (rate_max_q8 < rate_min_q8) rate_max_q8 = rate_min_q8;
        if (rate_init_q8 < rate_min_q8) rate_init_q8 = rate_min_q8;
        if (rate_init_q8 > rate_max_q8) rate_init_q8 = rate_max_q8;
        if (aimd_interval == 0) aimd_interval = 1;
        if (cbusy_sample_window == 0) cbusy_sample_window = 1;
        if (multi_rn_window_cycles == 0) multi_rn_window_cycles = 1;
        if (dbid_q_cap == 0) dbid_q_cap = 1;
        if (tx_dat_safe_limit_beats < max_req_beats) tx_dat_safe_limit_beats = max_req_beats;
        if (default_wr_beats == 0) default_wr_beats = 1;
        if (hird_inject_th == 0) hird_inject_th = 1;
        if (hird_transfer_th == 0) hird_transfer_th = 1;
        for (uint32_t i = 0; i < 4; ++i) {
            if (win_min[i] < max_req_beats) win_min[i] = max_req_beats;
            if (win_max[i] < win_min[i]) win_max[i] = win_min[i];
            if (win_init[i] < win_min[i]) win_init[i] = win_min[i];
            if (win_init[i] > win_max[i]) win_init[i] = win_max[i];
        }
    }

    static Params from_env() {
        auto env_u32 = [](const char* name, uint32_t dflt) {
            const char* v = std::getenv(name);
            if (v == nullptr || *v == '\0') return dflt;
            char* end = nullptr;
            const unsigned long n = std::strtoul(v, &end, 10);
            if (end == v) return dflt;
            return static_cast<uint32_t>(n);
        };
        Params p;
        p.enabled = env_u32("SRCFC_DLH_EN", 0) != 0;
        p.inner_loop_en = env_u32("SRCFC_DLH_INNER_EN", 1) != 0;
        p.outer_loop_en = env_u32("SRCFC_DLH_OUTER_EN", 1) != 0;
        p.dbid_pacing_en = env_u32("SRCFC_DLH_DBID_EN", 1) != 0;
        p.hird_inject_en = env_u32("SRCFC_DLH_HIRD_INJ_EN", 1) != 0;
        p.hird_transfer_en = env_u32("SRCFC_DLH_HIRD_XFER_EN", 1) != 0;
        p.retry_valve_en = env_u32("SRCFC_DLH_RETRY_EN", 1) != 0;
        p.max_req_beats = env_u32("SRCFC_DLH_MAX_BEATS", p.max_req_beats);
        p.ewma_shift = env_u32("SRCFC_DLH_EWMA_SHIFT", p.ewma_shift);
        p.link_bw_beats_per_cyc_q8 = env_u32("SRCFC_DLH_LINK_BW_Q8", p.link_bw_beats_per_cyc_q8);
        p.ff_healthy_pct = env_u32("SRCFC_DLH_FF_HEALTHY_PCT", p.ff_healthy_pct);
        p.ff_warn_pct = env_u32("SRCFC_DLH_FF_WARN_PCT", p.ff_warn_pct);
        p.ff_crit_pct = env_u32("SRCFC_DLH_FF_CRIT_PCT", p.ff_crit_pct);
        p.sideband_delay_cycles = env_u32("SRCFC_DLH_SB_DELAY", p.sideband_delay_cycles);
        p.bucket_cap_beats = env_u32("SRCFC_DLH_BUCKET_CAP", p.bucket_cap_beats);
        p.rate_init_q8 = env_u32("SRCFC_DLH_RATE_INIT_Q8", p.rate_init_q8);
        p.rate_max_q8 = env_u32("SRCFC_DLH_RATE_MAX_Q8", p.rate_max_q8);
        p.rate_min_q8 = env_u32("SRCFC_DLH_RATE_MIN_Q8", p.rate_min_q8);
        p.aimd_interval = env_u32("SRCFC_DLH_AIMD_INTV", p.aimd_interval);
        p.domain_mode = env_u32("SRCFC_DLH_DOMAIN_MODE", 0) == 0 ? DomainMode::AddrDecode : DomainMode::FeedbackPredict;
        p.win_init[0] = env_u32("SRCFC_DLH_L2_RD_INIT", p.win_init[0]);
        p.win_max[0] = env_u32("SRCFC_DLH_L2_RD_MAX", p.win_max[0]);
        p.win_init[1] = env_u32("SRCFC_DLH_HBM_RD_INIT", p.win_init[1]);
        p.win_max[1] = env_u32("SRCFC_DLH_HBM_RD_MAX", p.win_max[1]);
        p.win_init[2] = env_u32("SRCFC_DLH_L2_WR_INIT", p.win_init[2]);
        p.win_max[2] = env_u32("SRCFC_DLH_L2_WR_MAX", p.win_max[2]);
        p.win_init[3] = env_u32("SRCFC_DLH_HBM_WR_INIT", p.win_init[3]);
        p.win_max[3] = env_u32("SRCFC_DLH_HBM_WR_MAX", p.win_max[3]);
        p.cbusy_sample_window = env_u32("SRCFC_DLH_CBUSY_WIN", p.cbusy_sample_window);
        p.tx_dat_safe_limit_beats = env_u32("SRCFC_DLH_TX_DAT_LIMIT", p.tx_dat_safe_limit_beats);
        p.hird_inject_th = env_u32("SRCFC_DLH_HIRD_INJ_TH", p.hird_inject_th);
        p.hird_transfer_th = env_u32("SRCFC_DLH_HIRD_XFER_TH", p.hird_transfer_th);
        p.sanitize();
        return p;
    }
};

// ============================================================================
// Zero-Allocation 256-Bit Active-RN Tracker (for CBusy[2] multi-RN detection)
// ============================================================================
class MultiRnTracker {
   public:
    void reset() {
        cur_.fill(0);
        prev_.fill(0);
        cyc_ = 0;
    }

    void record(uint32_t src_rn_id) {
        const uint32_t idx = src_rn_id & 0xFFu;
        cur_[idx >> 6] |= (uint64_t(1) << (idx & 63u));
    }

    void tick(uint32_t window_cycles) {
        if (window_cycles == 0) window_cycles = 1;
        ++cyc_;
        if (cyc_ >= window_cycles) {
            prev_ = cur_;
            cur_.fill(0);
            cyc_ = 0;
        }
    }

    bool is_multi_rn() const {
        uint32_t cnt = 0;
        for (size_t i = 0; i < 4; ++i) {
            uint64_t u = cur_[i] | prev_[i];
            while (u != 0) {
                u &= (u - 1);
                ++cnt;
                if (cnt >= 2) return true;
            }
        }
        return false;
    }

   private:
    std::array<uint64_t, 4> cur_{};
    std::array<uint64_t, 4> prev_{};
    uint32_t cyc_ = 0;
};

// ============================================================================
// Layer 3: Write DBIDResp Pacing Valve (at 3DIO Bridge Bot->Top RSP path)
// ============================================================================
class DbidPacingValve {
   public:
    struct Entry {
        uint32_t tgt_rn = 0;
        uint32_t dbid = 0;
        uint32_t beats = 4;
        uint64_t payload_id = 0;
    };

    void reset() {
        q_.clear();
        pending_beats_ = 0;
        rr_cursor_ = 0;
        grants_ = 0;
        stalls_ = 0;
        drops_or_overflows_ = 0;
    }

    bool full(const Params& p) const { return q_.size() >= p.dbid_q_cap; }
    bool empty() const { return q_.empty(); }
    uint32_t queued_count() const { return static_cast<uint32_t>(q_.size()); }
    uint32_t pending_beats() const { return pending_beats_; }
    uint64_t grants() const { return grants_; }
    uint64_t stalls() const { return stalls_; }
    uint64_t overflows() const { return drops_or_overflows_; }

    bool enqueue(const Params& p, uint32_t tgt_rn, uint32_t dbid, uint32_t beats, uint64_t payload_id) {
        if (q_.size() >= p.dbid_q_cap) {
            ++drops_or_overflows_;
            return false;
        }
        Entry e;
        e.tgt_rn = tgt_rn;
        e.dbid = dbid;
        e.beats = beats ? beats : p.default_wr_beats;
        e.payload_id = payload_id;
        q_.push_back(e);
        return true;
    }

    // Attempt to release one DBIDResp/CompDBIDResp fairly across target RNs.
    // Guarantees anti-deadlock forward progress whenever pending_beats_ == 0 && tx_dat_occ == 0.
    bool try_pop_grant(const Params& p, uint32_t tx_dat_occ, uint64_t& out_payload_id) {
        if (q_.empty()) return false;

        if (!p.enabled || !p.dbid_pacing_en) {
            const Entry e = q_.front();
            q_.pop_front();
            out_payload_id = e.payload_id;
            return true;
        }

        const uint32_t n = static_cast<uint32_t>(q_.size());
        size_t chosen_idx = n;  // sentinel = none eligible

        // Round-robin scan by target RN starting from entry >= rr_cursor_
        uint32_t best_dist = UINT32_MAX;
        for (size_t i = 0; i < n; ++i) {
            const Entry& e = q_[i];
            const bool fit = (pending_beats_ + tx_dat_occ + e.beats <= p.tx_dat_safe_limit_beats) ||
                             (pending_beats_ == 0 && tx_dat_occ == 0);
            if (!fit) continue;
            const uint32_t rn_key = e.tgt_rn;
            const uint32_t dist = rn_key >= rr_cursor_ ? (rn_key - rr_cursor_) : (0x10000u + rn_key - rr_cursor_);
            if (dist < best_dist) {
                best_dist = dist;
                chosen_idx = i;
            }
        }

        if (chosen_idx == n) {
            ++stalls_;
            return false;
        }

        const Entry e = q_[chosen_idx];
        q_.erase(q_.begin() + static_cast<std::ptrdiff_t>(chosen_idx));
        pending_beats_ += e.beats;
        rr_cursor_ = e.tgt_rn + 1u;
        ++grants_;
        out_payload_id = e.payload_id;
        return true;
    }

    void on_write_dat_beat_sent() {
        if (pending_beats_ > 0) --pending_beats_;
    }

   private:
    std::deque<Entry> q_;
    uint32_t pending_beats_ = 0;
    uint32_t rr_cursor_ = 0;
    uint64_t grants_ = 0;
    uint64_t stalls_ = 0;
    uint64_t drops_or_overflows_ = 0;
};

// ============================================================================
// Component A: 3DIO Bridge Controller (one per 3DIO link)
// ============================================================================
class DioBridgeCtrl {
   public:
    void reset(const Params& p) {
        p_ = p;
        p_.sanitize();
        ff_rd_cycle_beats_ = 0;
        ewma_q8_s_ = 0;
        delay_rd_.fill(0);
        delay_wr_.fill(0);
        delay_idx_ = 0;
        sb_rd_out_ = 0;
        sb_wr_out_ = 0;
        rn_tracker_.reset();
        wr_req_beats_.clear();
        valve_.reset();
        sb_rd_warn_cycles_ = 0;
        sb_rd_crit_cycles_ = 0;
        sb_wr_crit_cycles_ = 0;
    }

    void set_params(const Params& p) {
        p_ = p;
        p_.sanitize();
    }
    const Params& params() const { return p_; }

    // Call when a Read REQ (AllowRetry=1 or normal) is accepted into Top->Bot 3DIO TX.
    void on_read_req_down(uint32_t beats, uint32_t src_rn_id) {
        if (!p_.enabled) return;
        ff_rd_cycle_beats_ += beats;
        rn_tracker_.record(src_rn_id);
    }

    // Call when a Write REQ is accepted into Top->Bot 3DIO TX (records beats for DBID pacing).
    void on_write_req_down(uint32_t src_rn_id, uint32_t txn_id, uint32_t beats) {
        if (!p_.enabled) return;
        rn_tracker_.record(src_rn_id);
        wr_req_beats_[make_req_key(src_rn_id, txn_id)] = beats ? beats : p_.default_wr_beats;
    }

    // Call when a DBIDResp / CompDBIDResp arrives from Bottom Die at 3DIO Bot->Top RSP path.
    bool enqueue_dbid_rsp(uint32_t tgt_rn_id, uint32_t txn_id, uint32_t dbid, uint64_t payload_id) {
        uint32_t beats = p_.default_wr_beats;
        const uint64_t key = make_req_key(tgt_rn_id, txn_id);
        auto it = wr_req_beats_.find(key);
        if (it != wr_req_beats_.end()) {
            beats = it->second;
            wr_req_beats_.erase(it);
        }
        return valve_.enqueue(p_, tgt_rn_id, dbid, beats, payload_id);
    }

    bool try_pop_dbid_grant(uint32_t tx_dat_occ, uint64_t& out_payload_id) {
        return valve_.try_pop_grant(p_, tx_dat_occ, out_payload_id);
    }

    bool dbid_queue_full() const { return valve_.full(p_); }
    bool dbid_queue_empty() const { return valve_.empty(); }

    // Call when one 64B write DAT beat is accepted/sent on Top->Bot 3DIO TX DAT.
    void on_write_dat_beat_sent() {
        if (!p_.enabled) return;
        valve_.on_write_dat_beat_sent();
    }

    // Call once per 3DIO bridge cycle after collecting this cycle's down-going read REQs.
    void tick_bridge(uint32_t rx_dat_occ, uint32_t rx_dat_cap, uint32_t tx_dat_occ, uint32_t tx_dat_cap) {
        if (!p_.enabled) return;

        // 1. Update EWMA Read-DAT rate estimator (fixed-point scaled by 2^ewma_shift).
        const uint64_t cur_q8 = uint64_t(ff_rd_cycle_beats_) << kRateShift;
        ewma_q8_s_ = ewma_q8_s_ - (ewma_q8_s_ >> p_.ewma_shift) + cur_q8;
        ff_rd_cycle_beats_ = 0;

        // 2. Feedforward level (0..3) compared against scaled link_bw_beats_per_cyc_q8.
        const uint64_t bw_scaled = uint64_t(p_.link_bw_beats_per_cyc_q8) << p_.ewma_shift;
        const uint64_t th_crit = (bw_scaled * p_.ff_crit_pct) / 100ull;
        const uint64_t th_warn = (bw_scaled * p_.ff_warn_pct) / 100ull;
        const uint64_t th_hlth = (bw_scaled * p_.ff_healthy_pct) / 100ull;
        uint8_t ff_lvl = 0;
        if (ewma_q8_s_ >= th_crit) {
            ff_lvl = 3;
        } else if (ewma_q8_s_ >= th_warn) {
            ff_lvl = 2;
        } else if (ewma_q8_s_ >= th_hlth) {
            ff_lvl = 1;
        }

        // 3. Feedback RX DAT and TX DAT levels.
        const uint8_t rx_lvl = queue_occ_to_level(rx_dat_occ, rx_dat_cap);
        const uint32_t wr_eff_occ = tx_dat_occ + valve_.pending_beats();
        const uint32_t wr_eff_cap = tx_dat_cap ? tx_dat_cap : p_.tx_dat_safe_limit_beats;
        const uint8_t tx_lvl = queue_occ_to_level(wr_eff_occ, wr_eff_cap);

        const uint8_t sb_rd_raw = p_.inner_loop_en ? std::max(rx_lvl, ff_lvl) : 0;
        const uint8_t sb_wr_raw = p_.inner_loop_en ? tx_lvl : 0;

        // 4. Sideband pipeline delay line.
        if (p_.sideband_delay_cycles == 0) {
            sb_rd_out_ = sb_rd_raw;
            sb_wr_out_ = sb_wr_raw;
        } else {
            const uint32_t len = p_.sideband_delay_cycles;
            sb_rd_out_ = delay_rd_[delay_idx_];
            sb_wr_out_ = delay_wr_[delay_idx_];
            delay_rd_[delay_idx_] = sb_rd_raw;
            delay_wr_[delay_idx_] = sb_wr_raw;
            delay_idx_ = (delay_idx_ + 1u) % len;
        }

        if (sb_rd_out_ >= 2) ++sb_rd_warn_cycles_;
        if (sb_rd_out_ == 3) ++sb_rd_crit_cycles_;
        if (sb_wr_out_ == 3) ++sb_wr_crit_cycles_;

        rn_tracker_.tick(p_.multi_rn_window_cycles);
    }

    uint8_t sb_rd() const { return (p_.enabled && p_.inner_loop_en) ? sb_rd_out_ : 0; }
    uint8_t sb_wr() const { return (p_.enabled && p_.inner_loop_en) ? sb_wr_out_ : 0; }
    bool is_multi_rn() const { return rn_tracker_.is_multi_rn(); }

    // Outer loop CBusy[2:0] fusion when Read DAT or Write RSP traverses 3DIO Bot->Top.
    uint32_t fuse_read_dat_cbusy(uint32_t cb_mem, uint32_t rx_dat_occ, uint32_t rx_dat_cap) const {
        if (!p_.enabled || !p_.outer_loop_en) return cb_mem;
        const uint8_t dio_lvl = queue_occ_to_level(rx_dat_occ, rx_dat_cap);
        return cbusy_fuse(cb_mem, dio_lvl, rn_tracker_.is_multi_rn());
    }

    uint32_t fuse_write_rsp_cbusy(uint32_t cb_mem, uint32_t tx_dat_occ, uint32_t tx_dat_cap) const {
        if (!p_.enabled || !p_.outer_loop_en) return cb_mem;
        const uint8_t dio_lvl = queue_occ_to_level(tx_dat_occ + valve_.pending_beats(),
                                                   tx_dat_cap ? tx_dat_cap : p_.tx_dat_safe_limit_beats);
        return cbusy_fuse(cb_mem, dio_lvl, rn_tracker_.is_multi_rn());
    }

    // Diagnostics
    uint64_t ewma_q8_scaled() const { return ewma_q8_s_; }
    uint32_t pending_dbid_beats() const { return valve_.pending_beats(); }
    uint64_t dbid_grants() const { return valve_.grants(); }
    uint64_t dbid_stalls() const { return valve_.stalls(); }
    uint64_t dbid_overflows() const { return valve_.overflows(); }
    uint64_t sb_rd_warn_cycles() const { return sb_rd_warn_cycles_; }
    uint64_t sb_rd_crit_cycles() const { return sb_rd_crit_cycles_; }
    uint64_t sb_wr_crit_cycles() const { return sb_wr_crit_cycles_; }

   private:
    static uint64_t make_req_key(uint32_t rn_id, uint32_t txn_id) {
        return (uint64_t(rn_id) << 32) | uint64_t(txn_id);
    }

    Params p_{};
    uint32_t ff_rd_cycle_beats_ = 0;
    uint64_t ewma_q8_s_ = 0;
    std::array<uint8_t, kMaxSidebandDelay> delay_rd_{};
    std::array<uint8_t, kMaxSidebandDelay> delay_wr_{};
    uint32_t delay_idx_ = 0;
    uint8_t sb_rd_out_ = 0;
    uint8_t sb_wr_out_ = 0;
    MultiRnTracker rn_tracker_;
    std::unordered_map<uint64_t, uint32_t> wr_req_beats_;
    DbidPacingValve valve_;
    uint64_t sb_rd_warn_cycles_ = 0;
    uint64_t sb_rd_crit_cycles_ = 0;
    uint64_t sb_wr_crit_cycles_ = 0;
};

// ============================================================================
// Component B: Memory/Cache Backend CBusy Tracker (HHA / L2Buf / DMC)
// ============================================================================
class MemCbusyTracker {
   public:
    void reset(uint32_t multi_rn_window_cycles = 32) {
        window_cycles_ = multi_rn_window_cycles ? multi_rn_window_cycles : 1;
        rn_tracker_.reset();
    }

    void on_req_access(uint32_t src_rn_id) { rn_tracker_.record(src_rn_id); }
    void tick() { rn_tracker_.tick(window_cycles_); }
    bool is_multi_rn() const { return rn_tracker_.is_multi_rn(); }

    uint8_t compute_cbusy(uint32_t occ, uint32_t cap) const {
        return cbusy_pack(queue_occ_to_level(occ, cap), rn_tracker_.is_multi_rn());
    }

   private:
    uint32_t window_cycles_ = 32;
    MultiRnTracker rn_tracker_;
};

// ============================================================================
// Component C: Requester (AIC / RN) Hybrid Controller
// ============================================================================
template <uint32_t kLinks = 8>
class RnHybridCtrl {
   public:
    struct TokenBucket {
        uint32_t tokens_q8 = 0;
        uint32_t rate_q8 = 0;
    };

    struct DomainWindow {
        uint32_t inflight_beats = 0;
        uint32_t win_limit = 32;
        uint32_t cnt_total = 0;
        uint32_t cnt_lv3_multi = 0;
        uint32_t cnt_lv2 = 0;
        uint32_t cnt_lv01 = 0;
    };

    struct TxnRecord {
        uint32_t link = 0;
        Domain dom = Domain::L2_RD;
        uint32_t beats = 0;
        bool is_write = false;
        uint32_t rd_beats_left = 0;
        uint32_t wr_beats_left = 0;
        bool comp_seen = false;
        uint32_t worst_cbusy = 0;
    };

    void reset(const Params& p) {
        p_ = p;
        p_.sanitize();
        cyc_ = 0;
        for (uint32_t l = 0; l < kLinks; ++l) {
            rd_bkt_[l].tokens_q8 = p_.bucket_cap_beats << kRateShift;
            rd_bkt_[l].rate_q8 = p_.rate_init_q8;
            wr_bkt_[l].tokens_q8 = p_.bucket_cap_beats << kRateShift;
            wr_bkt_[l].rate_q8 = p_.rate_init_q8;
            hbm_pred_[l] = p_.predict_reset_hbm;
        }
        for (size_t d = 0; d < 4; ++d) {
            win_[d] = DomainWindow{};
            win_[d].win_limit = p_.win_init[d];
        }
        txns_.clear();
        win_shrink_cnt_.fill(0);
        win_grow_cnt_.fill(0);
        retry_ack_cnt_ = 0;
        inner_block_cnt_ = 0;
        outer_block_cnt_ = 0;
    }

    void set_params(const Params& p) { reset(p); }
    const Params& params() const { return p_; }

    Domain classify(bool is_write, uint32_t link, bool addr_is_hbm) const {
        const uint32_t l = link < kLinks ? link : 0;
        const bool is_hbm = (p_.domain_mode == DomainMode::AddrDecode) ? addr_is_hbm : hbm_pred_[l];
        if (!is_write) {
            return is_hbm ? Domain::HBM_RD : Domain::L2_RD;
        }
        return is_hbm ? Domain::HBM_WR : Domain::L2_WR;
    }

    // Call once per RN clock cycle with the current visible sideband levels for each link.
    void tick_rn(const std::array<uint8_t, kLinks>& sb_rd, const std::array<uint8_t, kLinks>& sb_wr) {
        if (!p_.enabled || !p_.inner_loop_en) return;
        ++cyc_;
        const uint32_t cap_q8 = p_.bucket_cap_beats << kRateShift;
        const bool do_aimd = (cyc_ % p_.aimd_interval) == 0;

        for (uint32_t l = 0; l < kLinks; ++l) {
            refill_bucket(rd_bkt_[l], cap_q8);
            refill_bucket(wr_bkt_[l], cap_q8);
            if (do_aimd) {
                aimd_update(rd_bkt_[l], sb_rd[l]);
                aimd_update(wr_bkt_[l], sb_wr[l]);
            }
        }
    }

    bool can_issue(bool is_write, uint32_t link, Domain dom, uint32_t beats, bool allow_retry = true) const {
        if (!p_.enabled || !allow_retry) return true;
        const uint32_t l = link < kLinks ? link : 0;
        const uint32_t d = static_cast<uint32_t>(dom);
        const uint32_t b = beats ? beats : 1u;

        // Layer 2: Outer-loop per-domain window (always allow if inflight_beats == 0 to prevent deadlock)
        if (p_.outer_loop_en) {
            const DomainWindow& w = win_[d];
            if (w.inflight_beats > 0 && (w.inflight_beats + b > w.win_limit)) {
                return false;
            }
        }

        // Layer 1: Inner-loop per-link token bucket
        if (p_.inner_loop_en) {
            const TokenBucket& bkt = is_write ? wr_bkt_[l] : rd_bkt_[l];
            if (bkt.tokens_q8 < (b << kRateShift)) {
                return false;
            }
        }
        return true;
    }

    // Diagnostic probe returning 0=ok, 1=blocked by outer window, 2=blocked by inner token bucket.
    uint32_t block_reason(bool is_write, uint32_t link, Domain dom, uint32_t beats, bool allow_retry = true) const {
        if (!p_.enabled || !allow_retry) return 0;
        const uint32_t l = link < kLinks ? link : 0;
        const uint32_t d = static_cast<uint32_t>(dom);
        const uint32_t b = beats ? beats : 1u;
        if (p_.outer_loop_en) {
            const DomainWindow& w = win_[d];
            if (w.inflight_beats > 0 && (w.inflight_beats + b > w.win_limit)) return 1;
        }
        if (p_.inner_loop_en) {
            const TokenBucket& bkt = is_write ? wr_bkt_[l] : rd_bkt_[l];
            if (bkt.tokens_q8 < (b << kRateShift)) return 2;
        }
        return 0;
    }

    void record_block_stat(uint32_t reason) {
        if (reason == 1) ++outer_block_cnt_;
        else if (reason == 2) ++inner_block_cnt_;
    }

    void on_issue(uint32_t txn_id, bool is_write, uint32_t link, Domain dom, uint32_t beats, bool allow_retry = true) {
        if (!p_.enabled) return;
        const uint32_t l = link < kLinks ? link : 0;
        const uint32_t d = static_cast<uint32_t>(dom);
        const uint32_t b = beats ? beats : 1u;

        // Even if allow_retry == false bypassed admission, track inflight if we didn't want mismatch,
        // OR skip tracking AllowRetry=0 completely so it neither consumes window nor tokens.
        // We skip tracking AllowRetry=0 completely (it is an emergency/PCrdGrant/non-retryable transaction).
        if (!allow_retry) return;

        if (p_.inner_loop_en) {
            TokenBucket& bkt = is_write ? wr_bkt_[l] : rd_bkt_[l];
            const uint32_t cost = b << kRateShift;
            bkt.tokens_q8 = (bkt.tokens_q8 >= cost) ? (bkt.tokens_q8 - cost) : 0;
        }

        win_[d].inflight_beats += b;

        TxnRecord rec;
        rec.link = l;
        rec.dom = dom;
        rec.beats = b;
        rec.is_write = is_write;
        rec.rd_beats_left = is_write ? 0 : b;
        rec.wr_beats_left = is_write ? b : 0;
        rec.comp_seen = false;
        rec.worst_cbusy = 0;
        txns_[txn_id] = rec;
    }

    // Call on each returning Read DAT beat (CompData / DataSepResp).
    void on_read_dat_beat(uint32_t txn_id, uint32_t cbusy_3bit, bool is_hbm_hint = false) {
        if (!p_.enabled) return;
        auto it = txns_.find(txn_id);
        if (it == txns_.end()) return;
        TxnRecord& rec = it->second;
        if (rec.is_write) return;

        rec.worst_cbusy = cbusy_fuse(rec.worst_cbusy, cbusy_level(cbusy_3bit), cbusy_multi(cbusy_3bit));
        if (rec.rd_beats_left > 0) --rec.rd_beats_left;

        if (rec.rd_beats_left == 0) {
            finalize_txn(it, is_hbm_hint);
        }
    }

    // Call when a Write RSP arrives (DBIDResp, Comp, or CompDBIDResp).
    void on_write_rsp(uint32_t txn_id, bool is_comp, bool /*is_dbid*/, uint32_t cbusy_3bit, bool is_hbm_hint = false) {
        if (!p_.enabled) return;
        auto it = txns_.find(txn_id);
        if (it == txns_.end()) return;
        TxnRecord& rec = it->second;
        if (!rec.is_write) return;

        rec.worst_cbusy = cbusy_fuse(rec.worst_cbusy, cbusy_level(cbusy_3bit), cbusy_multi(cbusy_3bit));
        if (is_comp) rec.comp_seen = true;

        if (rec.comp_seen && rec.wr_beats_left == 0) {
            finalize_txn(it, is_hbm_hint);
        }
    }

    // Call when one 64B NCBWrData beat is sent by RN to the NoC.
    void on_write_dat_beat_sent(uint32_t txn_id) {
        if (!p_.enabled) return;
        auto it = txns_.find(txn_id);
        if (it == txns_.end()) return;
        TxnRecord& rec = it->second;
        if (!rec.is_write) return;

        if (rec.wr_beats_left > 0) --rec.wr_beats_left;

        if (rec.comp_seen && rec.wr_beats_left == 0) {
            finalize_txn(it, false);
        }
    }

    // Layer 4c: Call when RetryAck arrives for a tracked transaction -> immediate window refund.
    void on_retry_ack(uint32_t txn_id) {
        if (!p_.enabled || !p_.retry_valve_en) return;
        auto it = txns_.find(txn_id);
        if (it == txns_.end()) return;
        const uint32_t d = static_cast<uint32_t>(it->second.dom);
        if (win_[d].inflight_beats >= it->second.beats) {
            win_[d].inflight_beats -= it->second.beats;
        } else {
            win_[d].inflight_beats = 0;
        }
        ++retry_ack_cnt_;
        txns_.erase(it);
    }

    // Invariant check: returns 0 if all per-domain inflight beats match txns_ and windows are within bounds.
    uint32_t check_invariants() const {
        uint32_t errs = 0;
        std::array<uint32_t, 4> sum{};
        for (const auto& kv : txns_) {
            const uint32_t d = static_cast<uint32_t>(kv.second.dom);
            if (d >= 4) {
                ++errs;
                continue;
            }
            sum[d] += kv.second.beats;
        }
        for (size_t d = 0; d < 4; ++d) {
            if (sum[d] != win_[d].inflight_beats) ++errs;
            if (win_[d].win_limit < p_.win_min[d] || win_[d].win_limit > p_.win_max[d]) ++errs;
        }
        return errs;
    }

    // Accessors
    uint32_t inflight_beats(Domain dom) const { return win_[static_cast<size_t>(dom)].inflight_beats; }
    uint32_t win_limit(Domain dom) const { return win_[static_cast<size_t>(dom)].win_limit; }
    uint32_t rd_rate_q8(uint32_t link) const { return rd_bkt_[link < kLinks ? link : 0].rate_q8; }
    uint32_t wr_rate_q8(uint32_t link) const { return wr_bkt_[link < kLinks ? link : 0].rate_q8; }
    uint32_t rd_tokens_q8(uint32_t link) const { return rd_bkt_[link < kLinks ? link : 0].tokens_q8; }
    uint32_t wr_tokens_q8(uint32_t link) const { return wr_bkt_[link < kLinks ? link : 0].tokens_q8; }
    uint32_t active_txn_count() const { return static_cast<uint32_t>(txns_.size()); }
    uint64_t win_shrink_cnt(Domain dom) const { return win_shrink_cnt_[static_cast<size_t>(dom)]; }
    uint64_t win_grow_cnt(Domain dom) const { return win_grow_cnt_[static_cast<size_t>(dom)]; }
    uint64_t retry_ack_cnt() const { return retry_ack_cnt_; }
    uint64_t inner_block_cnt() const { return inner_block_cnt_; }
    uint64_t outer_block_cnt() const { return outer_block_cnt_; }

   private:
    void refill_bucket(TokenBucket& bkt, uint32_t cap_q8) {
        const uint32_t nxt = bkt.tokens_q8 + bkt.rate_q8;
        bkt.tokens_q8 = nxt > cap_q8 ? cap_q8 : nxt;
    }

    void aimd_update(TokenBucket& bkt, uint8_t sb_level) {
        uint32_t r = bkt.rate_q8;
        switch (sb_level & 0x3u) {
            case 0:
                r += p_.add_fast_q8;
                break;
            case 1:
                r += p_.add_slow_q8;
                break;
            case 2: {
                const uint32_t dec = std::max<uint32_t>(1u, r >> p_.mul_mild_shift);
                r = r > dec ? (r - dec) : p_.rate_min_q8;
                break;
            }
            case 3:
            default: {
                const uint32_t dec = std::max<uint32_t>(1u, r >> p_.mul_hard_shift);
                r = r > dec ? (r - dec) : p_.rate_min_q8;
                break;
            }
        }
        if (r < p_.rate_min_q8) r = p_.rate_min_q8;
        if (r > p_.rate_max_q8) r = p_.rate_max_q8;
        bkt.rate_q8 = r;
    }

    void finalize_txn(typename std::unordered_map<uint32_t, TxnRecord>::iterator it, bool is_hbm_hint) {
        const TxnRecord rec = it->second;
        const size_t d = static_cast<size_t>(rec.dom);
        if (win_[d].inflight_beats >= rec.beats) {
            win_[d].inflight_beats -= rec.beats;
        } else {
            win_[d].inflight_beats = 0;
        }
        if (p_.domain_mode == DomainMode::FeedbackPredict && !rec.is_write) {
            hbm_pred_[rec.link] = is_hbm_hint;
        }
        if (p_.outer_loop_en) {
            sample_cbusy(d, rec.worst_cbusy);
        }
        txns_.erase(it);
    }

    void sample_cbusy(size_t d, uint32_t cb) {
        DomainWindow& w = win_[d];
        ++w.cnt_total;
        const uint8_t lv = cbusy_level(cb);
        const bool multi = cbusy_multi(cb);
        if (lv == 3 && multi) {
            ++w.cnt_lv3_multi;
        } else if (lv == 2 || lv == 3) {
            ++w.cnt_lv2;
        } else {
            ++w.cnt_lv01;
        }

        if (w.cnt_total < p_.cbusy_sample_window) return;

        const uint32_t total = w.cnt_total;
        if (uint64_t(w.cnt_lv3_multi) * 100ull >= uint64_t(total) * p_.shrink_pct) {
            const uint32_t dec = std::max<uint32_t>(p_.win_step_down_min, w.win_limit >> p_.win_shrink_shift);
            const uint32_t next_w = w.win_limit > dec ? (w.win_limit - dec) : p_.win_min[d];
            w.win_limit = std::max(p_.win_min[d], next_w);
            ++win_shrink_cnt_[d];
        } else if (uint64_t(w.cnt_lv2 + w.cnt_lv3_multi) * 100ull >= uint64_t(total) * p_.hold_pct) {
            // Hold near 75% queue utilization target
        } else if (uint64_t(w.cnt_lv01) * 100ull >= uint64_t(total) * p_.grow_pct) {
            const uint32_t next_w = w.win_limit + p_.win_step_up;
            w.win_limit = std::min(p_.win_max[d], next_w);
            ++win_grow_cnt_[d];
        }

        w.cnt_total = 0;
        w.cnt_lv3_multi = 0;
        w.cnt_lv2 = 0;
        w.cnt_lv01 = 0;
    }

    Params p_{};
    uint64_t cyc_ = 0;
    std::array<TokenBucket, kLinks> rd_bkt_{};
    std::array<TokenBucket, kLinks> wr_bkt_{};
    std::array<bool, kLinks> hbm_pred_{};
    std::array<DomainWindow, 4> win_{};
    std::unordered_map<uint32_t, TxnRecord> txns_;
    std::array<uint64_t, 4> win_shrink_cnt_{};
    std::array<uint64_t, 4> win_grow_cnt_{};
    uint64_t retry_ack_cnt_ = 0;
    uint64_t inner_block_cnt_ = 0;
    uint64_t outer_block_cnt_ = 0;
};

// ============================================================================
// Layer 4a: HiRD Injection Guarantee (per Ring/Channel/Subchannel)
// ============================================================================
template <uint32_t kMaxNodes = 64>
class HirdRingGuard {
    static_assert(kMaxNodes <= 64, "HirdRingGuard supports up to 64 CS nodes per ring");

   public:
    void reset(const Params& p) {
        p_ = p;
        p_.sanitize();
        for (uint32_t d = 0; d < 2; ++d) {
            starve_cnt_[d].fill(0);
            starving_mask_[d] = 0;
            rr_winner_[d] = 0;
        }
        inject_throttle_cycles_ = 0;
    }

    void on_inject_cycle(uint32_t node, uint32_t dir, bool has_cand, bool injected, bool fc_blocked) {
        if (!p_.enabled || !p_.hird_inject_en) return;
        if (node >= kMaxNodes || dir >= 2) return;

        if (injected || !has_cand) {
            starve_cnt_[dir][node] = 0;
            starving_mask_[dir] &= ~(uint64_t(1) << node);
            if (starving_mask_[dir] != 0 && ((starving_mask_[dir] >> rr_winner_[dir]) & 1ull) == 0) {
                advance_winner(dir);
            }
            return;
        }

        // Only count true ring-slot starvation; do not count self-throttling by flow control.
        if (!fc_blocked) {
            ++starve_cnt_[dir][node];
            if (starve_cnt_[dir][node] >= p_.hird_inject_th) {
                const bool was_empty = (starving_mask_[dir] == 0);
                starving_mask_[dir] |= (uint64_t(1) << node);
                if (was_empty) rr_winner_[dir] = node;
            }
        }
    }

    bool should_throttle(uint32_t node, uint32_t dir) {
        if (!p_.enabled || !p_.hird_inject_en) return false;
        if (node >= kMaxNodes || dir >= 2) return false;
        if (starving_mask_[dir] == 0) return false;
        if (node == rr_winner_[dir]) return false;
        ++inject_throttle_cycles_;
        return true;
    }

    uint64_t starving_mask(uint32_t dir) const { return dir < 2 ? starving_mask_[dir] : 0; }
    uint32_t winner(uint32_t dir) const { return dir < 2 ? rr_winner_[dir] : 0; }
    uint64_t inject_throttle_cycles() const { return inject_throttle_cycles_; }

   private:
    void advance_winner(uint32_t dir) {
        const uint64_t m = starving_mask_[dir];
        if (m == 0) return;
        for (uint32_t off = 1; off <= kMaxNodes; ++off) {
            const uint32_t cand = (rr_winner_[dir] + off) % kMaxNodes;
            if ((m >> cand) & 1ull) {
                rr_winner_[dir] = cand;
                return;
            }
        }
    }

    Params p_{};
    std::array<std::array<uint32_t, kMaxNodes>, 2> starve_cnt_{};
    std::array<uint64_t, 2> starving_mask_{};
    std::array<uint32_t, 2> rr_winner_{};
    uint64_t inject_throttle_cycles_ = 0;
};

// ============================================================================
// Layer 4b: HiRD Transfer Guarantee (1-slot reservation at Bridge / 3DIO NI)
// ============================================================================
class TransferSlotReservation {
   public:
    void reset(const Params& p) {
        p_ = p;
        p_.sanitize();
        reserved_ = false;
        reserved_flit_id_ = 0;
        reservations_ = 0;
        rescues_ = 0;
    }

    void on_eject_fail(uint64_t flit_id, uint32_t eject_failed_times) {
        if (!p_.enabled || !p_.hird_transfer_en) return;
        if (!reserved_ && eject_failed_times >= p_.hird_transfer_th) {
            reserved_ = true;
            reserved_flit_id_ = flit_id;
            ++reservations_;
        }
    }

    bool can_accept_eject(uint64_t flit_id, uint32_t free_slots) const {
        if (!p_.enabled || !p_.hird_transfer_en) return free_slots > 0;
        if (free_slots == 0) return false;
        if (!reserved_) return true;
        if (flit_id == reserved_flit_id_) return true;
        return free_slots > 1;  // Protect the last 1 slot exclusively for reserved_flit_id_
    }

    void on_eject_success(uint64_t flit_id) {
        if (!p_.enabled || !p_.hird_transfer_en) return;
        if (reserved_ && flit_id == reserved_flit_id_) {
            reserved_ = false;
            reserved_flit_id_ = 0;
            ++rescues_;
        }
    }

    bool is_reserved() const { return reserved_; }
    uint64_t reserved_flit_id() const { return reserved_flit_id_; }
    uint64_t reservations() const { return reservations_; }
    uint64_t rescues() const { return rescues_; }

   private:
    Params p_{};
    bool reserved_ = false;
    uint64_t reserved_flit_id_ = 0;
    uint64_t reservations_ = 0;
    uint64_t rescues_ = 0;
};

}  // namespace srcfc_dlh
```

---

## 7. 分阶段集成手册（Stage 0 → Stage 5）

> **集成原则**：每一阶段只改动对应模块并跑完 §9 对应门禁后再进入下一阶段。各阶段均受 `Params` 的子开关控制，允许随时单层消融对比。

### Stage 0：勘察与零影响接入基线（`enabled = false`）
1. 放置 `srcfc_dlh.h` 与 `test_srcfc_dlh.cpp`，用目标机编译器跑通 §10 全部 12 项单测。
2. 在各模块成员中添加控制器实例（均初始化 `Params::from_env()`）：
   - `AIC` / RN 请求模块：`srcfc_dlh::RnHybridCtrl<8> m_dlhRn;`
   - `3DIO` 每条链路：`srcfc_dlh::DioBridgeCtrl m_dlhDio;` + `srcfc_dlh::TransferSlotReservation m_dlhXferRes;`
   - `HHA / L2Buf` 实例：`srcfc_dlh::MemCbusyTracker m_dlhMemCbusy;`
   - `TNetwork`（每 ring/channel/subchannel）：`srcfc_dlh::HirdRingGuard<64> m_dlhHird;`
3. 运行冒烟用例（`SRCFC_DLH_EN=0`），确认输出日志与修改前 **逐位一致**。

### Stage 1：接入 Layer 1 快速内环（前馈预估 + 侧带 + 令牌桶）
1. **3DIO 侧**（`3Dio.cpp`）：
   - 在读 REQ **确实**进入 Top→Bot TX 时（基于 Q7）：
     ```cpp
     if (m_dlhDio.params().enabled) {
         m_dlhDio.on_read_req_down(req_beats, req_src_rn_id);
     }
     ```
   - 每 3DIO 周期末尾（基于 Q8）：
     ```cpp
     m_dlhDio.tick_bridge(rx_dat_occ, rx_dat_cap, tx_dat_occ, tx_dat_cap);
     // 将 m_dlhDio.sb_rd() / m_dlhDio.sb_wr() 更新至本 die 的共享侧带数组 g_top_sb_rd[die][link] / g_top_sb_wr[die][link]
     ```
   - **禁止**把 Top Die 侧带暴露给 Bottom Die 或跨 Top Die 串用。
2. **RN / AIC 侧**：
   - 每 RN 周期开头读取当前 die 的侧带数组并 `m_dlhRn.tick_rn(sb_rd_arr, sb_wr_arr)`。
   - 发射准入前检查（此时仅开 `SRCFC_DLH_EN=1 SRCFC_DLH_INNER_EN=1 SRCFC_DLH_OUTER_EN=0 SRCFC_DLH_DBID_EN=0`）：
     ```cpp
     const auto dom = m_dlhRn.classify(is_write, link_idx, addr_is_hbm);
     if (!m_dlhRn.can_issue(is_write, link_idx, dom, beats, allow_retry)) {
         m_dlhRn.record_block_stat(m_dlhRn.block_reason(is_write, link_idx, dom, beats, allow_retry));
         // 跳过此项（若支持前瞻，尝试队列下一项）
     } else {
         // 成功发送后再记账！禁止在被下游 credit 挡住时调用 on_issue
         m_dlhRn.on_issue(txn_id, is_write, link_idx, dom, beats, allow_retry);
     }
     ```
   - **同步关闭 Ring 原生 NI 令牌桶流控**（`flowCtrl_En=false`）。

### Stage 2：接入 Layer 2 慢速外环（CBusy[2:0] + 四域窗口 + 前瞻）
1. **HHA / L2Buf 侧**（基于 Q12）：
   - 收到请求时调 `m_dlhMemCbusy.on_req_access(req.flit_srcid)`；每周期 `m_dlhMemCbusy.tick()`。
   - 构造返回 `CompData` / `DBIDResp` / `Comp` / `CompDBIDResp` 时：
     ```cpp
     if (m_dlhParams.enabled && m_dlhParams.outer_loop_en) {
         flit.flit_cbusy = m_dlhMemCbusy.compute_cbusy(queue_occ, queue_cap);
     }
     ```
2. **3DIO 侧**：
   - 读 DAT / 写 RSP 经 3DIO 返回 Top Die 发出时：
     ```cpp
     if (m_dlhDio.params().enabled && m_dlhDio.params().outer_loop_en) {
         if (is_dat) flit.flit_cbusy = m_dlhDio.fuse_read_dat_cbusy(flit.flit_cbusy, rx_dat_occ, rx_dat_cap);
         if (is_rsp) flit.flit_cbusy = m_dlhDio.fuse_write_rsp_cbusy(flit.flit_cbusy, tx_dat_occ, tx_dat_cap);
     }
     ```
3. **Ring NoC `CBusy` 合并补丁**（基于 Q13）：
   - 在 `TCsHighWay.cpp`、`TNetworkInterface.cpp`、`TNetworkInterfaceRbrg.cpp` 中，所有更新 `flit_cbusy` 的地方统一替换为：
     ```cpp
     flit->Datflit->flit_cbusy = srcfc_dlh::cbusy_ring_merge(flit->Datflit->flit_cbusy, ring_cbusy_lvl);
     // Rspflit 同理
     ```
   - 确认 COC（Q11）透传 `flit_cbusy` 时不将其清零。
4. **RN 完成回调与前瞻**：
   - 收到读 DAT beat：`m_dlhRn.on_read_dat_beat(dat.flit_txnid, dat.flit_cbusy, is_hbm_hint);`
   - 收到写 RSP：`m_dlhRn.on_write_rsp(rsp.flit_txnid, is_comp, is_dbid, rsp.flit_cbusy, is_hbm_hint);`
   - 发出 1 拍 `NCBWrData`：`m_dlhRn.on_write_dat_beat_sent(dat.flit_txnid);`
   - **前瞻队列伪代码**（防止 HBM 长尾阻塞 L2 窗口）：
     ```cpp
     const size_t scan_lim = std::min<size_t>(issue_q.size(), lookahead_depth);
     for (size_t i = 0; i < scan_lim; ++i) {
         auto& req = issue_q[i];
         if (has_addr_hazard(req)) continue;  // 同地址写保序不得跳过
         const auto dom = m_dlhRn.classify(req.is_write, req.link, req.addr_is_hbm);
         if (m_dlhRn.can_issue(req.is_write, req.link, dom, req.beats, req.allow_retry) && downstream_has_credit(req)) {
             issue_req(req);
             m_dlhRn.on_issue(req.txn_id, req.is_write, req.link, dom, req.beats, req.allow_retry);
             issue_q.erase(issue_q.begin() + i);
             break;
         }
     }
     ```

### Stage 3：接入 Layer 3 写 `DBIDResp` 门控阀
1. **3DIO 写 REQ 下行**：在 Write REQ 进入 3DIO TX 时调 `m_dlhDio.on_write_req_down(req.flit_srcid, req.flit_txnid, req_beats);`。
2. **3DIO Bot→Top RSP 分流**（基于 Q9）：
   - 收到 RSP flit：
     - 若为 `DBIDResp` 或 `CompDBIDResp` 且 `m_dlhDio.params().enabled && m_dlhDio.params().dbid_pacing_en`：
       放入暂存映射 `rsp_stash[payload_id] = flit`，调用 `m_dlhDio.enqueue_dbid_rsp(flit.flit_tgtid, flit.flit_txnid, flit.flit_dbid, payload_id)`。当 `m_dlhDio.dbid_queue_full()` 时对 Bottom Ring RSP 端口施加背压（`canAccept = false`）。
     - 若为 `Comp` / `PCrdGrant` / `RetryAck`：**直接走原直通 RSP 路径，绝不入阀门！**
   - 每 3DIO 周期尝试放行：当下游 Top Ring RSP TX 有空位及 credit 时：
     ```cpp
     uint64_t granted_id = 0;
     if (m_dlhDio.try_pop_dbid_grant(tx_dat_occ, granted_id)) {
         send_rsp_to_top(rsp_stash[granted_id]);
         rsp_stash.erase(granted_id);
     }
     ```
3. **3DIO 写 DAT 排空**：每当 1 拍 `NCBWrData` 在 Top→Bot 3DIO TX DAT 发出时调 `m_dlhDio.on_write_dat_beat_sent()`。

### Stage 4：接入 Layer 4 保底机制（RetryAck 退款 + HiRD 双保障）
1. **RetryAck 退款**：RN 收到 `RetryAck` 时立即调用 `m_dlhRn.on_retry_ack(rsp.flit_txnid)`；重发带 `AllowRetry=0` 时在 `can_issue`/`on_issue` 传 `allow_retry=false`。
2. **HiRD Injection Guard**（`TCsHighWay.cpp::tryLocalToWay`）：
   - 注入前检查 `if (!srcNI->m_l1SwapState && !srcNI->m_l2SwapState && m_dlhHird.should_throttle(cs_id, direction))` → 记 `fc_blocked=true` 并 `continue;`。
   - 本周期 `tryLocalToWay` 结束时，对每个 CS 统计是否注入成功并调用 `m_dlhHird.on_inject_cycle(cs_id, direction, has_cand, injected, fc_blocked)`。
3. **HiRD Transfer Guard**（3DIO Bridge / 跨环桥 NI）：
   - **前提检查（Q15）**：若目标端口已启用 `e-tag`（`TReserveState`），保持 `hird_transfer_en = false`；否则启用：
   - 弹出失败时：`m_dlhXferRes.on_eject_fail(flit->flitID, flit->eject_failed_times)`。
   - 准入判断：`canSendFlitToLocal` 中检查 `m_dlhXferRes.can_accept_eject(CurFlit->flitID, free_slots)`。
   - 弹出成功时：`m_dlhXferRes.on_eject_success(CurFlit->flitID)`。

### Stage 5：全量联调与仿真验收
同时打开全部 4 层（`SRCFC_DLH_EN=1`），跑通 §9 全部验收测试。

---

## 8. 可观测性与 PMU 计数器（必做）

在仿真结束析构或统计汇总函数中，必须打印并核对以下最小计数器集：

| 模块 | 必须输出的计数器 / 状态 | 作用 |
|---|---|---|
| **DioBridgeCtrl** | `ewma_q8_scaled()`、`sb_rd_warn_cycles()`、`sb_rd_crit_cycles()`、`sb_wr_crit_cycles()` | 确认读前馈早警触发与写反馈工作状态 |
| **DioBridgeCtrl (DBID)** | `pending_dbid_beats()`（结束时必须为 0）、`dbid_grants()`、`dbid_stalls()`、`dbid_overflows()` | 验证写门控生效且无挂起泄漏 |
| **RnHybridCtrl** | `inner_block_cnt()`、`outer_block_cnt()`、每域 `win_limit(d)`、`win_shrink_cnt(d)`、`win_grow_cnt(d)`、`retry_ack_cnt()`、`active_txn_count()`（结束时为 0）、`check_invariants()`（每周期/结束时为 0） | 确认四域窗口分化（L2 窄、HBM 宽）且无窗口会计泄漏 |
| **Ring / Hird** | `inject_throttle_cycles()`、`reservations()`、`rescues()`、Ring 总弹跳次数（`eject_failed_times` 累加） | 确认弹跳显著压降及保底未误触发 |

---

## 9. 分阶段验收标准

### 9.1 阶段门禁

1. **单元测试门禁**：§10 `test_srcfc_dlh.cpp` 经 `g++` 与 `clang++`（`-Wall -Wextra -Werror`）编译通过，输出 `ALL 12 srcfc_dlh TESTS PASSED`。
2. **关闭基线门禁（`SRCFC_DLH_EN=0`）**：跑目标仿真器基线用例，所有周期数、事务数、带宽、延迟指标与修改前 **100% 逐位相等**。
3. **守恒与不变式门禁（`SRCFC_DLH_EN=1`）**：
   - 整个仿真过程中，每个 RN 的 `m_dlhRn.check_invariants() == 0`。
   - 仿真排空退出时，所有 RN `active_txn_count() == 0`，所有 3DIO `pending_dbid_beats() == 0`、`dbid_overflows() == 0`。

### 9.2 五类业务负载验收矩阵（对比无流控 `off` 基线）

| 场景 | 关键预期行为方向与检查项 |
|---|---|
| **1. L2 Buffer 密集读** | `Win_L2_RD` 自适应收敛在较小窗口（如 16–32 拍）；Bottom Ring `CompData` 弹跳数较 `off` 大幅下降；P99 尾延迟显著降低；高吞吐保持。 |
| **2. HBM 持续流式读** | `sb_rd_warn_cycles > 0`（前馈在 `RX_DAT` 满前提前介入）；`Win_HBM_RD` 保持或放宽至大窗口（64–192 拍）；无锯齿欠载，3DIO 读带宽逼近高利用率。 |
| **3. L2 / HBM 密集写** | `dbid_stalls > 0` 且 `dbid_grants > 0`；Top Ring `NCBWrData` 弹跳数较 `off` 压降一个数量级以上（接近 0）；无死锁、无 `pending_dbid_beats` 残留。 |
| **4. L2 + HBM 混合读写并发** | `Win_HBM_RD` 因 HBM 拥塞缩窗时，`Win_L2_RD` 不被连带缩窗；L2 读延迟不因 HBM 拥塞发生明显恶化；双向 3DIO 吞吐均充分释放。 |
| **5. 极端单 Bank / 多核 Hotspot** | `CBusy[2]`（`multi_rn`）在多核并发时置 1 触发缩窗，单核独占时不误缩窗；即使极端满载触发 `RetryAck` 或注入饥饿，也能在有限周期内完整排空、不死锁不活锁。 |

---

## 10. 单元测试（完整可复制 `test_srcfc_dlh.cpp`）

将下列代码保存为 `test_srcfc_dlh.cpp`，编译并运行：

```bash
g++ -std=c++17 -Wall -Wextra -Werror -O2 -I<头文件路径> test_srcfc_dlh.cpp -o /tmp/test_srcfc_dlh_gcc && /tmp/test_srcfc_dlh_gcc
clang++ -std=c++17 -Wall -Wextra -Werror -O2 -I<头文件路径> test_srcfc_dlh.cpp -o /tmp/test_srcfc_dlh_clang && /tmp/test_srcfc_dlh_clang
```

```cpp
#include "srcfc_dlh.h"

#include <array>
#include <cassert>
#include <cstdint>
#include <iostream>

using namespace srcfc_dlh;

static Params make_test_params() {
    Params p;
    p.enabled = true;
    p.sanitize();
    return p;
}

// T1: enabled=false must be a complete no-op / unconditional pass.
static void test_t1_disabled_bypass() {
    Params p;
    p.enabled = false;
    p.sanitize();

    DioBridgeCtrl dio;
    dio.reset(p);
    dio.on_read_req_down(64, 1);
    dio.tick_bridge(100, 100, 100, 100);
    assert(dio.sb_rd() == 0);
    assert(dio.sb_wr() == 0);
    assert(dio.fuse_read_dat_cbusy(0x2u, 100, 100) == 0x2u);
    assert(dio.fuse_write_rsp_cbusy(0x5u, 100, 100) == 0x5u);

    uint64_t out_id = 0;
    assert(dio.enqueue_dbid_rsp(0, 1, 1, 777));
    assert(dio.try_pop_dbid_grant(100, out_id) && out_id == 777);

    RnHybridCtrl<8> rn;
    rn.reset(p);
    for (int i = 0; i < 1000; ++i) {
        const Domain d = rn.classify(false, 0, true);
        assert(rn.can_issue(false, 0, d, 8, true));
        rn.on_issue(static_cast<uint32_t>(i), false, 0, d, 8, true);
    }
    assert(rn.active_txn_count() == 0);
    assert(rn.check_invariants() == 0);

    HirdRingGuard<64> hird;
    hird.reset(p);
    for (int i = 0; i < 200; ++i) {
        hird.on_inject_cycle(0, 0, true, false, false);
    }
    assert(!hird.should_throttle(1, 0));

    TransferSlotReservation xfer;
    xfer.reset(p);
    xfer.on_eject_fail(99, 100);
    assert(!xfer.is_reserved());
    assert(xfer.can_accept_eject(100, 1));
}

// T2: Feedforward Read-DAT EWMA triggers early warning even when RX DAT FIFO is empty,
// and sideband delay line preserves exact cycle latency.
static void test_t2_feedforward_ewma_and_sideband_delay() {
    Params p = make_test_params();
    p.ewma_shift = 4;                  // 16-cycle EWMA
    p.link_bw_beats_per_cyc_q8 = 512;  // 2.0 beats/cycle
    p.ff_healthy_pct = 50;
    p.ff_warn_pct = 95;
    p.ff_crit_pct = 110;
    p.sideband_delay_cycles = 4;
    p.sanitize();

    DioBridgeCtrl dio;
    dio.reset(p);

    // Inject 4 beats/cycle (200% of link BW) with rx_dat_occ == 0 throughout.
    int first_warn_tick = -1;
    for (int t = 0; t < 40; ++t) {
        dio.on_read_req_down(4, 0);
        dio.tick_bridge(0, 24, 0, 24);
        if (dio.sb_rd() >= 2 && first_warn_tick < 0) {
            first_warn_tick = t;
        }
    }
    assert(first_warn_tick >= 4);
    assert(dio.sb_rd() == 3);

    // Verify exact 4-cycle delay line on step transition.
    dio.reset(p);
    p.ewma_shift = 1;  // fast EWMA (2 cycles)
    p.sideband_delay_cycles = 4;
    p.sanitize();
    dio.reset(p);
    // Cycle 0: inject huge burst so sb_rd_raw becomes 3 immediately on cycle 0.
    dio.on_read_req_down(16, 0);
    dio.tick_bridge(0, 24, 0, 24);
    assert(dio.sb_rd() == 0);  // delay 0
    for (int c = 1; c <= 3; ++c) {
        dio.tick_bridge(0, 24, 0, 24);
        assert(dio.sb_rd() == 0);  // cycles 1,2,3 still 0
    }
    dio.tick_bridge(0, 24, 0, 24);
    assert(dio.sb_rd() == 3);  // cycle 4 observes cycle 0's level
}

// T3: Token bucket AIMD shift math, floor/max clamp, and bucket_cap >= max_req_beats sanitization.
static void test_t3_token_bucket_aimd_and_sanitize() {
    Params p = make_test_params();
    p.max_req_beats = 8;
    p.bucket_cap_beats = 2;  // deliberately smaller than max_req_beats
    p.rate_init_q8 = 512;
    p.rate_max_q8 = 512;
    p.rate_min_q8 = 32;
    p.aimd_interval = 4;
    p.mul_hard_shift = 2;  // x3/4
    p.add_fast_q8 = 32;
    p.sanitize();
    assert(p.bucket_cap_beats >= 8);

    RnHybridCtrl<8> rn;
    rn.reset(p);

    std::array<uint8_t, 8> sb_rd{};
    std::array<uint8_t, 8> sb_wr{};
    sb_rd[0] = 3;  // hard cut

    for (int i = 0; i < 4; ++i) rn.tick_rn(sb_rd, sb_wr);
    assert(rn.rd_rate_q8(0) == 384);  // 512 - 512/4 = 384
    assert(rn.wr_rate_q8(0) == 512);  // WR bucket untouched

    // Hammer with sb_rd[0] = 3 until hitting floor rate_min_q8
    for (int i = 0; i < 200; ++i) rn.tick_rn(sb_rd, sb_wr);
    assert(rn.rd_rate_q8(0) == p.rate_min_q8);

    // Recover with sb_rd[0] = 0
    sb_rd[0] = 0;
    for (int i = 0; i < 4; ++i) rn.tick_rn(sb_rd, sb_wr);
    assert(rn.rd_rate_q8(0) == p.rate_min_q8 + p.add_fast_q8);
}

// T4: CBusy[2:0] packing, 3DIO fusion, and Ring CBusy[2] bit preservation.
static void test_t4_cbusy_pack_fuse_and_ring_merge() {
    const uint8_t mem_cb = cbusy_pack(1, true);  // 0b101 = 5
    assert(cbusy_level(mem_cb) == 1);
    assert(cbusy_multi(mem_cb) == true);

    // 3DIO has level 2, multi false -> fused must be level 2, multi true (0b110 = 6)
    const uint32_t fused = cbusy_fuse(mem_cb, 2, false);
    assert(cbusy_level(fused) == 2);
    assert(cbusy_multi(fused) == true);

    // Ring eject CBusy = 1 (lower than fused level 2) -> stays 2 and keeps multi bit!
    const uint32_t ring_merged_lo = cbusy_ring_merge(fused, 1);
    assert(cbusy_level(ring_merged_lo) == 2);
    assert(cbusy_multi(ring_merged_lo) == true);

    // Ring eject CBusy = 3 (higher than fused level 2) -> rises to 3 and MUST STILL KEEP multi bit!
    const uint32_t ring_merged_hi = cbusy_ring_merge(fused, 3);
    assert(cbusy_level(ring_merged_hi) == 3);
    assert(cbusy_multi(ring_merged_hi) == true);
}

// T5: 4-domain outer window isolation, multi-RN gating on shrink, hold at lv2, linear grow at lv0/1.
static void test_t5_outer_window_domain_isolation() {
    Params p = make_test_params();
    p.inner_loop_en = false;
    p.cbusy_sample_window = 8;
    p.win_init = {32, 64, 32, 64};
    p.win_min = {16, 16, 16, 16};
    p.win_max = {64, 192, 64, 192};
    p.win_shrink_shift = 2;  // -25%
    p.win_step_up = 4;
    p.sanitize();

    RnHybridCtrl<8> rn;
    rn.reset(p);

    // Case A: HBM_RD sees lv3 WITHOUT multi_rn -> must NOT shrink (single-RN protection).
    uint32_t txn = 1;
    for (int i = 0; i < 8; ++i) {
        const Domain d = rn.classify(false, 0, true);
        assert(d == Domain::HBM_RD);
        rn.on_issue(txn, false, 0, d, 4, true);
        for (int b = 0; b < 4; ++b) rn.on_read_dat_beat(txn, cbusy_pack(3, false));
        ++txn;
    }
    assert(rn.win_limit(Domain::HBM_RD) == 64);
    assert(rn.win_shrink_cnt(Domain::HBM_RD) == 0);

    // Case B: HBM_RD sees lv3 WITH multi_rn -> shrinks 64 -> 48, while L2_RD stays 32!
    for (int i = 0; i < 8; ++i) {
        rn.on_issue(txn, false, 0, Domain::HBM_RD, 4, true);
        for (int b = 0; b < 4; ++b) rn.on_read_dat_beat(txn, cbusy_pack(3, true));
        ++txn;
    }
    assert(rn.win_limit(Domain::HBM_RD) == 48);
    assert(rn.win_shrink_cnt(Domain::HBM_RD) == 1);
    assert(rn.win_limit(Domain::L2_RD) == 32);

    // Case C: L2_RD sees lv2 -> holds at 32.
    for (int i = 0; i < 8; ++i) {
        rn.on_issue(txn, false, 0, Domain::L2_RD, 4, true);
        for (int b = 0; b < 4; ++b) rn.on_read_dat_beat(txn, cbusy_pack(2, true));
        ++txn;
    }
    assert(rn.win_limit(Domain::L2_RD) == 32);

    // Case D: HBM_RD sees lv0/1 -> grows linearly 48 -> 52.
    for (int i = 0; i < 8; ++i) {
        rn.on_issue(txn, false, 0, Domain::HBM_RD, 4, true);
        for (int b = 0; b < 4; ++b) rn.on_read_dat_beat(txn, cbusy_pack(1, true));
        ++txn;
    }
    assert(rn.win_limit(Domain::HBM_RD) == 52);
    assert(rn.check_invariants() == 0);
}

// T6: Multi-beat read tracks worst CBusy across beats and releases only on final beat.
static void test_t6_multi_beat_read_worst_cbusy() {
    Params p = make_test_params();
    p.inner_loop_en = false;
    p.cbusy_sample_window = 1;
    p.win_init[1] = 64;
    p.sanitize();

    RnHybridCtrl<8> rn;
    rn.reset(p);

    rn.on_issue(10, false, 2, Domain::HBM_RD, 4, true);
    assert(rn.inflight_beats(Domain::HBM_RD) == 4);

    // Beat 1: lv0, Beat 2: lv3+multi, Beat 3: lv0 -> still inflight
    rn.on_read_dat_beat(10, cbusy_pack(0, false));
    rn.on_read_dat_beat(10, cbusy_pack(3, true));
    rn.on_read_dat_beat(10, cbusy_pack(0, false));
    assert(rn.inflight_beats(Domain::HBM_RD) == 4);
    assert(rn.active_txn_count() == 1);

    // Beat 4: lv0 -> completes with worst_cbusy = lv3+multi -> shrinks window 64 -> 48
    rn.on_read_dat_beat(10, cbusy_pack(0, false));
    assert(rn.inflight_beats(Domain::HBM_RD) == 0);
    assert(rn.active_txn_count() == 0);
    assert(rn.win_limit(Domain::HBM_RD) == 48);
    assert(rn.check_invariants() == 0);
}

// T7: Write lifecycle for separate DBIDResp+Comp AND combined CompDBIDResp.
static void test_t7_write_lifecycle_separate_and_combined() {
    Params p = make_test_params();
    p.inner_loop_en = false;
    p.sanitize();

    RnHybridCtrl<8> rn;
    rn.reset(p);

    // Subcase A: Separate DBIDResp -> 4 beats NCBWrData -> Comp
    rn.on_issue(101, true, 0, Domain::L2_WR, 4, true);
    assert(rn.inflight_beats(Domain::L2_WR) == 4);
    rn.on_write_rsp(101, /*is_comp=*/false, /*is_dbid=*/true, cbusy_pack(1, false));
    assert(rn.inflight_beats(Domain::L2_WR) == 4);
    for (int b = 0; b < 4; ++b) rn.on_write_dat_beat_sent(101);
    assert(rn.inflight_beats(Domain::L2_WR) == 4);  // waiting for Comp
    rn.on_write_rsp(101, /*is_comp=*/true, /*is_dbid=*/false, cbusy_pack(1, false));
    assert(rn.inflight_beats(Domain::L2_WR) == 0);

    // Subcase B: Combined CompDBIDResp BEFORE NCBWrData beats finish!
    rn.on_issue(102, true, 0, Domain::HBM_WR, 4, true);
    assert(rn.inflight_beats(Domain::HBM_WR) == 4);
    rn.on_write_rsp(102, /*is_comp=*/true, /*is_dbid=*/true, cbusy_pack(2, true));
    // Must NOT release yet because 4 write data beats have not been sent!
    assert(rn.inflight_beats(Domain::HBM_WR) == 4);
    assert(rn.active_txn_count() == 1);
    for (int b = 0; b < 3; ++b) {
        rn.on_write_dat_beat_sent(102);
        assert(rn.inflight_beats(Domain::HBM_WR) == 4);
    }
    rn.on_write_dat_beat_sent(102);  // 4th beat completes transaction
    assert(rn.inflight_beats(Domain::HBM_WR) == 0);
    assert(rn.active_txn_count() == 0);
    assert(rn.check_invariants() == 0);
}

// T8: FeedbackPredict mode mid-flight predictor flip keeps window accounting invariant.
static void test_t8_feedback_predict_midflight_flip() {
    Params p = make_test_params();
    p.inner_loop_en = false;
    p.domain_mode = DomainMode::FeedbackPredict;
    p.predict_reset_hbm = false;
    p.sanitize();

    RnHybridCtrl<8> rn;
    rn.reset(p);

    // Issue txn 1 & txn 2 while predictor is L2_RD
    const Domain d1 = rn.classify(false, 0, false);
    const Domain d2 = rn.classify(false, 0, false);
    assert(d1 == Domain::L2_RD && d2 == Domain::L2_RD);
    rn.on_issue(1, false, 0, d1, 8, true);
    rn.on_issue(2, false, 0, d2, 8, true);
    assert(rn.inflight_beats(Domain::L2_RD) == 16);

    // Txn 1 returns with is_hbm_hint = true -> flips link 0 predictor to HBM_RD
    for (int b = 0; b < 8; ++b) rn.on_read_dat_beat(1, 0, /*is_hbm_hint=*/true);
    assert(rn.inflight_beats(Domain::L2_RD) == 8);
    assert(rn.inflight_beats(Domain::HBM_RD) == 0);

    // Txn 3 issues into HBM_RD while txn 2 (originally L2_RD) is still in flight
    const Domain d3 = rn.classify(false, 0, false);
    assert(d3 == Domain::HBM_RD);
    rn.on_issue(3, false, 0, d3, 8, true);
    assert(rn.inflight_beats(Domain::L2_RD) == 8);
    assert(rn.inflight_beats(Domain::HBM_RD) == 8);
    assert(rn.check_invariants() == 0);

    // Complete txn 2 & txn 3 -> both exit their original domains cleanly
    for (int b = 0; b < 8; ++b) rn.on_read_dat_beat(2, 0, /*is_hbm_hint=*/false);
    for (int b = 0; b < 8; ++b) rn.on_read_dat_beat(3, 0, /*is_hbm_hint=*/true);
    assert(rn.inflight_beats(Domain::L2_RD) == 0);
    assert(rn.inflight_beats(Domain::HBM_RD) == 0);
    assert(rn.check_invariants() == 0);
}

// T9: RetryAck refunds window beats immediately; AllowRetry=0 bypasses all admission blocks.
static void test_t9_retry_ack_and_allow_retry_zero() {
    Params p = make_test_params();
    p.win_init[0] = 16;
    p.win_min[0] = 16;
    p.bucket_cap_beats = 16;
    p.sanitize();

    RnHybridCtrl<8> rn;
    rn.reset(p);

    rn.on_issue(200, false, 0, Domain::L2_RD, 8, true);
    rn.on_issue(201, false, 0, Domain::L2_RD, 8, true);
    assert(rn.inflight_beats(Domain::L2_RD) == 16);
    assert(!rn.can_issue(false, 0, Domain::L2_RD, 8, true));
    assert(rn.block_reason(false, 0, Domain::L2_RD, 8, true) == 1);  // blocked by outer window

    // AllowRetry=0 (PCrdGrant reissue) MUST bypass both outer window and empty token bucket!
    assert(rn.can_issue(false, 0, Domain::L2_RD, 8, /*allow_retry=*/false));
    rn.on_issue(202, false, 0, Domain::L2_RD, 8, /*allow_retry=*/false);
    assert(rn.inflight_beats(Domain::L2_RD) == 16);  // AllowRetry=0 does not consume window

    // RetryAck on txn 201 refunds 8 beats immediately (window is no longer blocking)
    rn.on_retry_ack(201);
    assert(rn.inflight_beats(Domain::L2_RD) == 8);
    assert(rn.retry_ack_cnt() == 1);
    assert(rn.block_reason(false, 0, Domain::L2_RD, 8, true) == 2);  // only token bucket needs refill

    // Refill token bucket for 4 cycles (4 * 2.0 beats/cycle = 8 beats) -> can_issue becomes true
    std::array<uint8_t, 8> zero_sb{};
    for (int c = 0; c < 4; ++c) rn.tick_rn(zero_sb, zero_sb);
    assert(rn.can_issue(false, 0, Domain::L2_RD, 8, true));
    assert(rn.check_invariants() == 0);
}

// T10: DbidPacingValve gating, write DAT beat release, round-robin fairness, and anti-deadlock escape.
static void test_t10_dbid_pacing_valve() {
    Params p = make_test_params();
    p.tx_dat_safe_limit_beats = 8;
    p.default_wr_beats = 4;
    p.sanitize();

    DioBridgeCtrl dio;
    dio.reset(p);

    // RN 1 and RN 2 send 4-beat Write REQs
    dio.on_write_req_down(1, 10, 4);
    dio.on_write_req_down(1, 11, 4);
    dio.on_write_req_down(2, 20, 4);

    assert(dio.enqueue_dbid_rsp(1, 10, 1, 1001));
    assert(dio.enqueue_dbid_rsp(1, 11, 2, 1002));
    assert(dio.enqueue_dbid_rsp(2, 20, 3, 2001));

    uint64_t id = 0;
    // Grant 1: RN 1 txn 10 (pending 0 -> 4)
    assert(dio.try_pop_dbid_grant(/*tx_dat_occ=*/0, id) && id == 1001);
    assert(dio.pending_dbid_beats() == 4);

    // Grant 2: RR cursor is now 2, so RN 2 txn 20 wins ahead of RN 1 txn 11! (pending 4 -> 8)
    assert(dio.try_pop_dbid_grant(/*tx_dat_occ=*/0, id) && id == 2001);
    assert(dio.pending_dbid_beats() == 8);

    // Grant 3: blocked because pending(8) + 4 > limit(8)
    assert(!dio.try_pop_dbid_grant(/*tx_dat_occ=*/0, id));
    assert(dio.dbid_stalls() == 1);

    // Send 4 beats of NCBWrData -> pending drops 8 -> 4 -> Grant 3 succeeds
    for (int b = 0; b < 4; ++b) dio.on_write_dat_beat_sent();
    assert(dio.pending_dbid_beats() == 4);
    assert(dio.try_pop_dbid_grant(/*tx_dat_occ=*/0, id) && id == 1002);
    assert(dio.pending_dbid_beats() == 8);

    // Drain remaining 8 beats
    for (int b = 0; b < 8; ++b) dio.on_write_dat_beat_sent();
    assert(dio.pending_dbid_beats() == 0);

    // Anti-deadlock escape: an oversized 16-beat write (> safe limit 8) still grants when idle!
    dio.on_write_req_down(3, 30, 16);
    assert(dio.enqueue_dbid_rsp(3, 30, 4, 3001));
    assert(dio.try_pop_dbid_grant(/*tx_dat_occ=*/0, id) && id == 3001);
}

// T11: HiRD Injection Guarantee (ignores FC-blocked, triggers at threshold, RR across starving nodes).
static void test_t11_hird_injection_guarantee() {
    Params p = make_test_params();
    p.hird_inject_th = 4;
    p.sanitize();

    HirdRingGuard<64> hird;
    hird.reset(p);

    // FC-blocked cycles must NOT increment starvation counter
    for (int c = 0; c < 10; ++c) {
        hird.on_inject_cycle(2, 0, true, false, /*fc_blocked=*/true);
    }
    assert(hird.starving_mask(0) == 0);
    assert(!hird.should_throttle(5, 0));

    // 4 real ring-slot starvation cycles on node 2 and node 5
    for (int c = 0; c < 4; ++c) {
        hird.on_inject_cycle(2, 0, true, false, /*fc_blocked=*/false);
        hird.on_inject_cycle(5, 0, true, false, /*fc_blocked=*/false);
    }
    assert(hird.starving_mask(0) == ((1ull << 2) | (1ull << 5)));
    assert(hird.winner(0) == 2);
    assert(!hird.should_throttle(2, 0));  // winner node 2 allowed
    assert(hird.should_throttle(5, 0));   // peer starving node 5 throttled
    assert(hird.should_throttle(9, 0));   // non-starving node 9 throttled

    // Once node 2 succeeds in injecting, RR advances winner to node 5!
    hird.on_inject_cycle(2, 0, true, /*injected=*/true, false);
    assert(hird.winner(0) == 5);
    assert(!hird.should_throttle(5, 0));
    assert(hird.should_throttle(2, 0));

    // Node 5 injects -> mask becomes 0, normal injection resumes for all nodes
    hird.on_inject_cycle(5, 0, true, /*injected=*/true, false);
    assert(hird.starving_mask(0) == 0);
    assert(!hird.should_throttle(2, 0));
    assert(!hird.should_throttle(9, 0));
}

// T12: HiRD Transfer Guarantee (1-slot reservation protects last slot for bouncing flit).
static void test_t12_hird_transfer_reservation() {
    Params p = make_test_params();
    p.hird_transfer_th = 4;
    p.sanitize();

    TransferSlotReservation xfer;
    xfer.reset(p);

    // Below threshold: any flit can take the last slot
    xfer.on_eject_fail(500, 3);
    assert(!xfer.is_reserved());
    assert(xfer.can_accept_eject(999, /*free_slots=*/1));

    // At threshold: reserves for flit 500
    xfer.on_eject_fail(500, 4);
    assert(xfer.is_reserved());
    assert(xfer.reserved_flit_id() == 500);
    assert(!xfer.can_accept_eject(999, /*free_slots=*/1));  // other flit blocked on last slot
    assert(xfer.can_accept_eject(999, /*free_slots=*/2));   // other flit allowed if >= 2 slots free
    assert(xfer.can_accept_eject(500, /*free_slots=*/1));   // reserved flit admitted to last slot

    // Eject succeeds -> reservation released
    xfer.on_eject_success(500);
    assert(!xfer.is_reserved());
    assert(xfer.rescues() == 1);
    assert(xfer.can_accept_eject(999, /*free_slots=*/1));
}

int main() {
    test_t1_disabled_bypass();
    test_t2_feedforward_ewma_and_sideband_delay();
    test_t3_token_bucket_aimd_and_sanitize();
    test_t4_cbusy_pack_fuse_and_ring_merge();
    test_t5_outer_window_domain_isolation();
    test_t6_multi_beat_read_worst_cbusy();
    test_t7_write_lifecycle_separate_and_combined();
    test_t8_feedback_predict_midflight_flip();
    test_t9_retry_ack_and_allow_retry_zero();
    test_t10_dbid_pacing_valve();
    test_t11_hird_injection_guarantee();
    test_t12_hird_transfer_reservation();
    std::cout << "ALL 12 srcfc_dlh TESTS PASSED\n";
    return 0;
}
```

---

## 11. 常见陷阱、禁止事项与排查表

### 11.1 禁止事项
- **禁止** 在 `CBusy` 合并时直接写 `flit_cbusy = lvl`（会抹掉 `bit[2]` multi-RN 标志）。
- **禁止** 把 `DBIDResp` 与 `Comp` / `PCrdGrant` 放在同一个会阻塞的 RSP 队列里。
- **禁止** 用 `RetryAck` 拦截 DAT/RSP/SNP 通道，或对 `AllowRetry=0` 请求再次做窗口/令牌拦截。
- **禁止** 在 `CompDBIDResp` 到达时直接释放写窗口（必须等 `NCBWrData` 全部发完）。
- **禁止** 把被源端流控门控的等待周期计入 HiRD 注入饥饿计数器。
- **禁止** 在已启用 `e-tag`（`TReserveState`）的端口上重复开启 `TransferSlotReservation`。
- **禁止** 同时打开 Ring 原生 NI 令牌桶流控 `flowCtrl_En=true` 与 `srcfc_dlh`。

### 11.2 故障排查表

| 症状 | 最可能原因 | 修复方法 |
|---|---|---|
| 打开后 HBM 读带宽依然只有 ~60% 并周期性抖动 | 前馈 EWMA 未触发（`on_read_req_down` 漏调用，或 `link_bw_beats_per_cyc_q8` 配成 1.0 而实际 3DIO 是 2.0 beats/cyc） | 核对 3DIO 带宽与 `ff_warn_pct`，打印 `ewma_q8_scaled()` 与 `sb_rd_warn_cycles()` |
| HBM 拥塞时所有核都不缩窗 | Ring `TCsHighWay`/`TNetworkInterface` 覆盖清零了 `CBusy[2]`，或 `MemCbusyTracker::on_req_access` 传入了固定 ID | 全仓检索 `flit_cbusy =` 替换为 `cbusy_ring_merge()`；检查 `src_rn_id` |
| 写测试发生协议死锁 | `DBIDResp` 阀门把 `Comp`/`PCrdGrant` 堵住了；或 `tx_dat_safe_limit_beats < max_req_beats` | 将 `Comp`/`PCrdGrant` 走直通队列；确认 `Params::sanitize()` 已运行 |
| `check_invariants()` 非零或窗口持续缩小归零 | `CompDBIDResp` 提前释放、`RetryAck` 未调 `on_retry_ack()`、或被 credit 拒收的重试 REQ 多次调用 `on_issue()` | 确保 `on_issue()` 只在下游**真正接受**请求那一拍调用一次 |
| `TransferSlotReservation` 开启后死锁 | 与现有 `e-tag` (`TReserveState`) 抢占最后一个缓冲槽 | 关闭 `hird_transfer_en` 或确认该端口 `etagEn=false` |
| 双向混合流量吞吐反而下降 | Ring 原生 NI 令牌桶流控 `flowCtrl_En` 未关，形成双重限流 | 确认配置中所有通道 `flowCtrl_En = false` |

---

## 12. 交付报告模板（实现 Agent 完成后填写）

```markdown
## srcfc_dlh 实现与验证交付报告

### 1. Pre-Flight 勘察结论摘要
- PORT_LOG.md 路径：
- Q1–Q18 关键适配决策（如 DomainMode 选用 AddrDecode 还是 FeedbackPredict、link_bw 换算值、e-tag 共存方式）：

### 2. 修改与新增文件清单
- 新增：`srcfc_dlh.h`、`test_srcfc_dlh.cpp`
- 修改（附简述）：

### 3. 编译与单元测试结果
- `g++` 命令与完整输出：
- `clang++` 命令与完整输出：

### 4. 分阶段验收结果
- Stage 0 (`SRCFC_DLH_EN=0`) 逐位一致比对结果：
- Stage 1–5 各负载对比基线指标（吞吐、平均/P99 延迟、Ring 弹跳数、`check_invariants()`、残留 `pending_dbid_beats`）：

### 5. 未决风险或需硬件确认项
- （若无填“无”）
```
