# DV200 NoC 拓扑复现（die0–die6：1× AI_BOTTOM_DIE + 6× AI_TOP_DIE）

> 范围：`esl/TOP/top_Davinci/export_dv200_12top_2bot`（chip_version 1982）+ `esl/MODEL/Ring` + `esl/MODEL/SoC_MP_1982`。
>
> **die 范围**：本文只展开 **die0–die6**：die0 = AI_BOTTOM_DIE，die1–die6 = AI_TOP_DIE。
> `soc_md.cfg` 还实例化了 die7–die13，但它们是 die0–die6 的复制（die7 = die0 复制，die8–die13 = die1–die6 复制），
> 本文不重复展开；die7 只作为 D2D 对端出现一次（复制体的端口号与 die0 完全镜像）。
>
> 目标：把 die0–die6 的 NoC 复现到“可据此实现”的程度，覆盖 Ring 模型的所有模块/子模块；对接节点模块简洁说明；
> i-tag/e-tag、cbusy 流控、RBRG SWAP（L1/L2）给出可实现的详细描述；并汇总硬件性能相关的 setup（频率、时延、带宽、缓冲、credit）。
>
> 配套图：`DV200_NOC_TOPOLOGY.svg`（同目录）。SVG 是给“人”的：每个 H 环、V 环对的逐 CS 挂接、全部 3DIO/HA 的 H·V 两端挂接、
> D2D/D2U 的 ring/CS 与对端、top die 逐 CS 挂接、机制面板、逐环时延、性能 setup；Markdown 是给“AI agent / 实现者”的：
> 机器可解析的表格 + 伪代码 + 校验脚本。
>
> 证据分级：
> - **【配置】**：仓库配置文件中的直接事实，给出路径；行号可能随文件变化，优先按内容搜索。
> - **【代码】**：源码中的直接事实，给出 `文件:行号`。
> - **【推断】** / **⚠️**：由多处配置交叉推导、但仓库中没有单一权威声明；已列入 §14 待确认项。

## 0. 结论摘要

| 项 | 值 | 证据 |
|---|---|---|
| 本文展开的 die | **7 颗**：AI_BOTTOM_DIE = die0；AI_TOP_DIE = die1–die6 | 【配置】`soc_md.cfg` 的 `number_of_die` / `die_type` |
| 未展开的 die | die7–die13 是 die0–die6 的复制（die7=die0，die8–13=die1–6），仍实例化，但本文不重复描述 | 【配置】`soc_md.cfg` |
| IO die | die14、die15 在 DAW/地址映射中被引用，但不在 `number_of_die 14` 内，**本导出不实例化** | 【配置】`soc_md.cfg`、`parameter_AI_bottom/daw.cfg`；【代码】`SoC_MD.cpp:880-905,195` |
| AI_TOP_DIE NoC | 每 die **2 个 ring × 21 CS**，FullRing；每 ring 18 个 NI（10 AIC + 8 COC）；die1–6 共 6 颗 | 【配置】`parameter_AI_top/ring_cfg/manyring.csv`、`Network_parameter0/1.csv` |
| AI_BOTTOM_DIE NoC | die0：**28 个 ring**：H-Ring 0–11、V-Ring 12–27；共 **840 CS**；FullRing | 【配置】`parameter_AI_bottom/ring_cfg/manyring.csv`、`Network_parameter0..27.csv` |
| bottom ring 上 NI | die0：**434 个 NI** = 193×2（1x2 Bridge）+ 48×1（1x1 Bridge） | 【配置】`manyring.csv` 的 `ConnectDev` 展开 |
| bottom 设备 ID | die0：**241**：96 3DIO + 96 HA + 32 D2D_SLLC + 16 D2U_SLLC + 1 STARS | 【配置】同上 |
| 跨环 ConnectPoint | die0：**192** 条：96 cc + 96 cw；每条每通道/子通道在两端各 1 个 RBRG NI，共 **2304 个 RBRG NI** | 【配置】`manyring.csv`；【代码】`TMultiRing.cpp` RBRG 创建 |
| top↔bottom 3DIO | **48 条 3DIO 链路**：die0→die1–6，每 top die 8 条 | 【配置】`daw.cfg` 的 `3Dio_link_connect` |
| die0↔die7 D2D | **28 条 D2D SLLC 链路**（SLLC 1–7、9–15、17–23、25–31；0/8/16/24 为 PG/未用） | 【配置】`daw.cfg` 的 `sllc_d2d_link_connect` / `sllc_d2d_pg_list` |
| bottom→IO D2U | 配置 10 条（SLLC 1–5、7–11 → IO14 0–9），IO die14 未实例化，**本导出 0 条链被创建** | 【配置】`daw.cfg`；【代码】`SoC_MD.cpp` |
| 每 ring 通道/子通道 | REQ 1、RSP 2、SNP 1、DAT 2（bottom/top 相同）；IO die 为 2/2/0/2 | 【配置】各 `manyring.csv`；`parameter_base/sllc_d2u_common.toml` |
| NoC 频率 | bottom 1.8 GHz；top 2.5 GHz | 【配置】`parameter_AI_bottom/TopologyAndIDMap.cfg`、`parameter_AI_top/TopologyAndIDMap.cfg` 的 `noc_clk_frequency` |

**下面三条是本次必须实现清楚的东西，先给结论：**

- **i-tag**：注入侧“占位再替换”标签。本地 flit 因 highway slot 被占用而等待 ≥ `2 × itagThreshold` 周期后，把正在经过的 highway flit 标成本 CS 的 tag（`sender_tagged`），等本地 flit 到队头时替换它。每个 CS×方向最多 1 个 i-tag（`m_haveItag`）。详见 §10.3。
- **e-tag**：弹出侧“slot 预留”。flit 想弹出到本地 NI 但 NI 输出缓冲满/credit 不足时，在 CS 上对该 NI 的该方向打 tag（每个 NI 每方向 1 个 tag、全局最多 `m_maxReserveSlots=1` 个预留 slot）；之后从该 CS 来的 flit 在 `etagReserveCycle` 窗口内优先获得该 slot。bottom 的 `etagReserveCycle` **未配置（初值 0）**，top 为 **10**。详见 §10.4。
- **RBRG SWAP**：RBRG NI 的 L1 swap（`l1SwapEn`，输出余量 <3 进入 / >5 退出，按 2 个 flit 换一次方向，cc/cw 两侧初始方向不同）+ L2 swap（进入后持续 `l2SwapDuration=42` 周期，期间把去程“绕到主环 `swapMainRing = 0 1 12 13`”，RBRG 重算下一跳）。详见 §10.5。

## 1. 芯片级组织

### 1.1 die 类型与 ID

`soc_md.cfg`：

```text
number_of_die       14
die_type            1 0 0 0 0 0 0 1 0 0 0 0 0 0  # top, bottom, io
```

- `die_type[i]=1` → `AI_TOP_DIE`；`die_type[i]=0` → `AI_BOTTOM_DIE`；`die_type[i]=2` → `IO_DIE`（枚举见 `esl/MODEL/chi_interface/include/chi_common.h` 的 `DIE_TYPE`）。
- 因此 die0 = AI_BOTTOM_DIE，die1–die6 = AI_TOP_DIE，die7 = AI_BOTTOM_DIE，die8–die13 = AI_TOP_DIE。
- **die7–die13 与 die0–die6 完全同构**（同一套 `parameter_AI_*`），只是 die id 不同；NoC 结构不需要再画/再写。

### 1.2 die 间连接（die0–die6 范围）

```text
AI_BOTTOM_DIE die0 ── 3DIO ×48 ── AI_TOP_DIE die1..die6（每 top die 8 条）
AI_BOTTOM_DIE die0 ── D2D SLLC ×28 ── AI_BOTTOM_DIE die7（die7 = die0 复制，不展开）
AI_BOTTOM_DIE die0 ── D2U SLLC ×10（配置）── IO_DIE die14（未实例化，本导出不建链）
（die7–die13 的链路是上述链路的复制，本文不重复统计）
```

- **3DIO**：bottom die 的 3DIO 端口挂在本 die 的 H 环对和 V 环对上（1 个“3DIO 链路索引 i”在 bottom 侧是 **两个 id**：`0x100+i` 在 H 环对、`0x101+i` 在 V 环对）；top die 侧不是 ring 端口，而是 `3Dio` 模块的 top 端口接到 top die 的 **COC `IO_PORT`**。
- **D2D SLLC**：只连接两颗 bottom die（die0 ↔ die7）；top die 没有 D2D/D2U SLLC ring 端口。
- **D2U SLLC**：bottom die 侧经 L0/L1 两级 Xbar 接 ring；IO die 侧本应直接接 ring。本导出 IO die 不存在，`SoC_MD` 遇到不存在的 die 直接跳过，所以链不创建。

【配置】`daw.cfg`；【代码】`SoC_MD.cpp`。

## 2. NoC 逻辑模型：所有模块/子模块

### 2.1 类层次

```text
TMultiRing                         // 每个 die 一个；读 manyring.csv，建环/路由/桥/Xbar
├── TRing[m_ringCnt]               // 单个逻辑环
│   ├── TNetwork[4 channel][sub]   // 每个 通道×子通道 一个网络
│   │   ├── TRingConfig            // 拓扑、链路延迟、单环最短路径、etagReserveCycle、fc 表
│   │   ├── TCrossStation[CS]      // 每个 CS
│   │   │   ├── TCsHighWay         // CC/CW 双向 Highway；注入/弹出/直通/U-turn/Push/leaf-tag/i-tag/L2 swap 标记
│   │   │   ├── TCsConfig          // CS 级配置（延迟、方向、路由）
│   │   │   └── TNetworkInterfaceBase* m_niList[UP/DOWN]
│   │   │       ├── TNetworkInterface       // 普通 NI（UP、DOWN 都用它）
│   │   │       └── TNetworkInterfaceRbrg   // 跨环 NI（ConnectPoint 两端）
│   │   └── TReserveState          // 每个 NI 输出侧一个：e-tag slot 预留状态
│   └── TBridge[m_bridgeList]      // 挂在 ring 上的 Bridge（1x1 或 1x2）
├── TBridge[m_manyBridgeList]      // 不归属单个 ring 的 1x2 Bridge
├── TSchedulerBridge[...]          // 跨 die Bridge 调度器（不归属 ring，避免时序耦合）
├── TNetworkInterfaceXbar[...]     // D2D/D2U SLLC Xbar（NIXbar）
└── TConnectNode[...]              // ConnectPoint 描述
```

### 2.2 模块/子模块职责（全部）

| 模块/子模块 | 职责 | 实现要点 |
|---|---|---|
| `TMultiRing` | 每个 die 的 NoC 顶层 | 解析 `manyring.csv`；建 `TRing`、`TBridge`、`TConnectNode`、`TNetworkInterfaceXbar`；生成 `m_routerMap[channel][srcPort][tgtPort]`；`getGoSwapMainRingCs()` 实现 L2 swap 的主环目标 |
| `TRing` | 单个 ring | 按 `CHANNEL_NUM=4` × 子通道数例化 `TNetwork`；持有 `m_fcCfg`；`isHRing(id)=id<m_hRingCnt` |
| `TNetwork` | 单通道×子通道网络 | 建 `TCrossStation` 数组；`constructRing()` 连 CC/CW 邻居（FullRing 首尾闭合）；`m_fcNet` 反向流控网；Floyd 最短路径 |
| `TCrossStation` | ring 上的 CS | 持有 `TCsHighWay` + `m_niList[UP/DOWN]`；`calOutputDirection()` 选 CC/CW；`pre_work/ work/ xfer` 调度 |
| `TCsHighWay` | CS → CS 的双向通路 | `m_highWayBuf[0]=CC`、`[1]=CW`；每个方向每周期最多注入/弹出 1 个 flit；`tryLocalToWay / tryWayToLocal / tryUTurn / tryItagProcess / tryRbrgSlotProcess / pushMechanism / mark_lvl2_swap / updateCbusy` |
| `TNetworkInterfaceBase` | NI 基类 | Share Buffer → Split Buffer（CC/CW）→ Input Head → Highway；`candidateArb()`；credit；L1/L2 swap 状态机；e-tag（`TReserveState`）；cbusy 计算 |
| `TNetworkInterface` | 普通 NI | 设备注入/弹出；DMT 路由优化；`ratioRouting`；HA/SLLC/UB 专用方向选择；`grantReserveSlot()`、`popFlitFromOut()` |
| `TNetworkInterfaceRbrg` | 跨环 NI | `ConnectPoint` 两端成对创建、`setrbrgNI()` 互指；`reInitializeNetworkFlit()`：过环后重算方向/目标 CS；L2 swap 的 `getThisRingTgt()` 重算；`m_indexOfMergeList` 合并索引 |
| `TNetworkInterfaceXbar` | D2D/D2U SLLC Xbar | `NIXBAR_PIPE` / `NIXBAR_CROSSBAR`；可选 `NIXBAR_MERGE`；`TXbarChannel` 按方向/通道/子通道 |
| `TBridge` | 设备 ↔ ring 桥 | 1x1 或 1x2；CHI flit ↔ `NetworkFlit`；`initializeRoutingInfo()`；`pick_NI_to_insert()`；WRR counter；credit |
| `TSchedulerBridge` | 跨 die Bridge 调度 | 持有一组 `TBridge*`，不归属任何 ring |
| `TConnectNode` | `ConnectPoint` 描述 | `srcRing/srcCs/srcPort/dstRing/dstCs/dstPort/srcCfg/dstCfg`；每通道是否启用 |
| `TReserveState` | e-tag slot 预留 | `tryToTag/checkSlotReserved/grantReserveSlot/clearReserveBit`；`m_maxReserveSlots=1` |
| `TRingConfig` | 单环配置 | `CS_NUM/Node_list/Topology/Link`；`m_linkLatencyList`；`m_oneCycleLatency`；`m_etagReserveCycle`；Floyd；`flowCtrl*` 表 |
| `TCsConfig` | CS 配置 | 路由表、延迟、方向、U-turn 标记、跨环 slot 权限 |
| `TPortConfig` | NI 端口配置 | buffer 深度、in/out latency、maxSplitNum、swap、ratioRouting、wrrD2uWeight、cbusy、i-tag 阈值 |
| `TFlowCtrlLog` / `FlowControlUnit` | 全局流控 | `global_flow_control_ring_en` 时把 ring 注册到 `FlowControlUnit`，供跨 ring/跨 die 协调 |
| `TDaw` | 地址交织 / 端口映射表（`esl/MODEL/Utility/TDaw.cpp`，每 die 一个，不传 flit） | 解析 `daw.cfg`：HA/L2/SLLC/D2D/D2U/3DIO 端口表、`m_portIdToPartitionMap`、`m_sllcLinkInfo`、PA/Vgroup 映射；向 `TMultiRing`/`TBridge` 提供 `isD2DSllcPort()`/`isD2USllcPort()`/`getPaPort()`/`getD2DSllcPortIdx()` 等查询。设备侧数据通路是 `TNetworkInterfaceXbar`/SLLC（§14-24） |

【代码】`esl/MODEL/Ring/doc/ring_model_spec.md` 的 §7/§4；`esl/MODEL/Ring/include/*.h`。

### 2.3 通道与子通道

| die 类型 | REQ | RSP | SNP | DAT | 每 ring 的 `TNetwork` 数 |
|---|---:|---:|---:|---:|---:|
| AI_TOP_DIE | 1 | 2 | 1 | 2 | 6 |
| AI_BOTTOM_DIE | 1 | 2 | 1 | 2 | 6 |
| IO_DIE（配置，不实例化） | 2 | 2 | 0 | 2 | 6（SNP 子通道 0） |

- 一个 `ConnectPoint` 在每端都建 **每通道×子通道各 1 个 RBRG NI**；所以每端 6 个 RBRG NI，一条 CP 两端共 12 个，192 条 CP 共 **2304** 个。
- 一个 NI 的“端口号”在 `manyring.csv` 里是 `UP`/`DOWN`（同一个 CS 的两个 NI 槽位）；本导出全部设备都挂 `UP`。

【配置】各 `manyring.csv`；`parameter_base/sllc_d2u_common.toml` 的 `sub_chn_cnt_list = [[1,2,1,2],[2,2,0,2]]`。

### 2.4 1x1 与 1x2 Bridge

`ConnectDev` 行有两种长度：

- **1x1**（12 个 attach token = 4 channel × 1 NI × 3 字段）：一个设备节点对一个 ring NI。
- **1x2**（24 个 attach token = 4 channel × 2 NI × 3 字段）：一个设备节点对两个 ring NI；两个 NI 一般位于成对的两条 ring 的同一 CS。

本导出：

| die | 1x1 | 1x2 | 说明 |
|---|---:|---:|---|
| AI_TOP_DIE | 36 | 0 | AIC 20 + COC 16 |
| AI_BOTTOM_DIE | 48 | 193 | D2D 32 + D2U 16；3DIO 96 + HA 96 + STARS 1 |
| IO_DIE（配置） | 10 | 79 | D2U 10；UB 70 + CCUM 3 + TATP 3 + PCIE 3 |

> 注意：**96 个 3DIO 设备 ID 分成 48 个“3DIO 链路索引”**：索引 i 在 bottom 侧对应 `0x100+i`（1x2，H 环对）和 `0x101+i`（1x2，V 环对），各 2 个 NI → 每条 3DIO 链路在 bottom ring 上有 **4 个 NI**。

【配置】`manyring.csv`；【代码】`TMultiRing.cpp` 的 `connectDevice()`；`ring_model_spec.md` §11.1。

### 2.5 路由

| 路由类型 | 生成函数 | 路径 |
|---|---|---|
| 0-hop（同 ring） | `generate0HopRouter()` | `[src, tgt]`，方向由 `calOutputDirection()` 决定 |
| 1-hop（H↔V） | `generate1HopRouter()` | `[src, conSrc, conDst, tgt]`，经一个 `ConnectPoint` |
| 2-hop（V→H→V） | `generate2HopRouter()` | `[src, con1st_v, con1st_h, con2nd_h, con2nd_v, tgt]`，经一个 H-Ring 中转 |
| V-ring Detour | `generateVringDetourRouter()` | SLLC_D2D 流量绕行非瓶颈 V-ring |
| SpecialRoute | `manyring.csv` | 直接覆盖 `m_routerMap`（本导出无此配置行） |
| 地址→HA/PA 映射 | `TDaw::getV200InterleaveInfo*()` | 地址交织（IPoly/Rand），产出 haId/hhaPipId/PA，非 NoC 数据通路 |
| ratioRouting | `TNetworkInterface::pushFlitToIn()` | 按 `ratioOptimal:ratioReverse` 在最优/相反 CC-CW 方向分流 |
| WRR | `TBridge` | `m_wrrCounter[channel][sub]`；`d2dSllcCnt/d2uSllcCnt/3dioCnt` 计数（WL 由 `TDaw` 端口表提供） |
| L2 swap 目标扩展 | `getGoSwapMainRingCs()` | 把 `m_tgtCs/m_tgtport` 扩展到主环（`swapMainRing`）上的 CP 位置 |
| adaptive / once-sec-swap 重算 | `pushFlitToIn()` / RBRG `reInitializeNetworkFlit()` | 进入下一环后用 `getThisRingTgt()` 重算本环目标 |

- 本导出 `routingStrategy1Hop 2`（总路径最短）、`routingStrategy2Hop 0`（1+3 segment 最短）；`aic3dioAllTgtEn 1`。
- 1x2 Bridge 的两个 NI 可以互为备份：`pick_NI_to_insert()` 支持 `dualRingRouteFlag`、`dualRingRRFlag`、`adaptRouteFlag`；HA/3DIO 的 `port_*.toml` 都开了 `dualRingRRFlag`。

【代码】`ring_model_spec.md` §10；`TMultiRing.cpp` 路由生成函数。

### 2.6 仲裁、流控、swap（概览；细节见 §10）

- Highway 仲裁：CC 输入 / CW 输入 / 本地 UP / 本地 DOWN 竞争同一方向上的 flit slot；RR + `TReserveState`。
- NI 候选仲裁 `candidateArb()`：从 CC/CW 两个 Input Head 里选一个注入方向（优先级见 §10.3.4）。
- 1x2 Bridge NI 选择 `pick_NI_to_insert()`：`dualRingRouteFlag`、`dualRingRRFlag`、`adaptRouteFlag`。
- 流控：`fc_config.csv`（默认全关）；`Network_parameter_common.csv` 给水线/惩罚表；`m_fcNet` 沿 Highway **相反方向**传播 `fc_flit`。
- swap：L1（NI 级 cc/cw 转向）+ L2（主环绕行，42 周期）；`port_ChangeRing_cc/cw.toml` 的 `[dat] l1SwapDirection` 分别 0/1。
- U-turn：弹出失败时反向重新注入（`HalfRing` 端点 CS 最重要；本导出全是 FullRing）。
- Push：高优先级抢占普通 slot。
- leaf-tag：限制跨环 slot 占用；i-tag/e-tag 管理注入/弹出标签。
- cbusy：NI 侧 buffer 占用/弹出失败 → flit 上的 `flit_cbusy` 1..3，供上层限流。

## 3. 供 AI agent 实现的解析顺序

### 3.1 解析 die

1. 读 `soc_md.cfg` 的 `number_of_die`、`die_type`；die0–6 按本文展开，die7–13 直接引用 die0–6 的同一份结构。
2. 对每颗 die 选择 `parameter_AI_bottom/` 或 `parameter_AI_top/` 作为 `cfgPath`。

### 3.2 解析每个 die 的 `manyring.csv`（顺序敏感）

1. 读头部：`sub_channel_cnt`（4 个数）→ 每通道子通道数；`ring_cnt`；`Hring_cnt`。
2. 读 `routingStrategy1Hop / routingStrategy2Hop / swapMainRing / aic3dioAllTgtEn / d2dSllcAllTgtEn` 等全局开关。
3. 读 `portIdGroup`、`sllcSpecialSecSwap`（本导出只有 `portIdGroup 0..15`）。
4. 读 `ConnectPoint`：每条 → 一个 `TConnectNode`；对每个 channel×sub 在两端 CS 各建 1 个 `TNetworkInterfaceRbrg`，并 `setrbrgNI()` 互指。
5. 读 `ConnectDev`：按 token 数判 1x1（12）或 1x2（24）；每 3 个 token = `(ring, cs, port)`；1x2 的第二个 NI 在后 12 个 token 里。
6. 读 `Network_parameter{i}.csv`：`CS_NUM/Node_list/Topology/Link`；建 `m_linkLatencyList[cs][port]`（`Link` 第 3 个数）；Floyd 最短路径。
7. 读 `Network_parameter_common.csv`：`m_etagReserveCycle`（缺失则 0）、`inoutStatWinSize/Num`（cbusy 窗口）、top 的 `flowCtrl*` 表。
8. 读每个设备行引用的 `port_*.toml`：`TPortConfig`；校验 `maxSplitNum` 与 `l1SwapDirection` 的约束（§10.5.6）。

### 3.3 解析 die 间连接

1. bottom 的 `daw.cfg`：
   - `3Dio_daw_entry`（48 个 id）、`3Dio_link_connect`（48 行：`srcDie srcIoId tgtDie tgtIoId bufId bufIoPortId`）；
   - `sllc_d2d_daw_entry`/`sllc_d2d_link_connect`、`sllc_d2u_daw_entry`/`sllc_d2u_link_connect`；
   - `sllc_d2d_xbar`/`sllc_d2d_xbar_merge`/`sllc_d2d_pg_list`/`sllc_d2u_pg_list`。
2. 3DIO：对每条 link（bottom 侧 `srcIoId = i`）建两个 bottom 3DIO 设备：`0x100+i`（H 环对）与 `0x101+i`（V 环对）。top 侧：`tgtDie = 1 + i/8`，top 3DIO 端口 `0x50 + (i%8)`，COC 组 `bufId = i%8`。
3. D2D：`sllc_d2d_link_connect` 的 `srcSllcId/tgtSllcId` 是 **SLLC 实例编号**（十进制/十六进制皆可），映射到 ring 端口用 `manyring.csv` 中的 `D2D_SLLC 0x<srcSllcId>`（即端口 ID 数值 = SLLC 编号）。
4. D2U：同理，`sllc_d2u_link_connect` 的目标 die 若 ≥ `number_of_die` → 跳过建链，但 bottom 侧 ring NI 与 Xbar 仍然存在。

### 3.4 校验清单

| 校验项 | top die1–6（每颗） | bottom die0 |
|---|---|---|
| ring 数 | 2 | 28 |
| CS 总数 | 42 | 840 |
| 每 ring `TNetwork` 数 | 6 | 6 |
| ring NI 数 | 36 | 434 |
| 1x1 Bridge | 36 | 48 |
| 1x2 Bridge | 0 | 193 |
| ConnectPoint | 0 | 192（96 cc + 96 cw） |
| RBRG NI | 0 | 2304 |
| 3DIO 链路 | 8（top 端口） | 48（bottom 侧 48 个索引 / 96 个设备 ID） |
| D2D 链路 | 0 | 28（对端 die7 为复制） |
| D2U 链路 | 0 | 10 配置 / 0 实例化 |

> 计数口径：上表按“每颗 die”统计；die0–die6 范围内合计 = 1×bottom + 6×top。全导出 14 die 再乘 2（die7–13 复制），本文不采用该口径。

## 4. 关键源码/配置索引

| 内容 | 位置 |
|---|---|
| die 类型枚举 | `esl/MODEL/chi_interface/include/chi_common.h`（`DIE_TYPE`） |
| die 配置解析 / 建 die | `esl/MODEL/SoC_MP_1982/src/SoC_MD.cpp` |
| bottom die 设备/Xbar 例化 | `esl/MODEL/SoC_MP_1982/src/SoC.cpp` |
| Ring 顶层/路由/RBRG | `esl/MODEL/Ring/src/TMultiRing.cpp` |
| 单环/CS/Highway | `esl/MODEL/Ring/src/TNetwork.cpp`、`TCrossStation.cpp`、`TCsHighWay.cpp` |
| NI 基类/普通 NI | `esl/MODEL/Ring/src/TNetworkInterfaceBase.cpp`、`TNetworkInterface.cpp` |
| RBRG NI | `esl/MODEL/Ring/src/TNetworkInterfaceRbrg.cpp` |
| Xbar | `esl/MODEL/Ring/src/TNetworkInterfaceXbar.cpp` |
| Bridge | `esl/MODEL/Ring/src/TBridge.cpp` |
| e-tag 状态 | `esl/MODEL/Ring/src/TReserveState.cpp` |
| Ring 文档 | `esl/MODEL/Ring/doc/ring_model_spec.md` |
| top ring 配置 | `parameter_AI_top/ring_cfg/` |
| bottom ring 配置 | `parameter_AI_bottom/ring_cfg/` |
| bottom/top DAW | `parameter_AI_bottom/daw.cfg`、`parameter_AI_top/daw.cfg` |
| SLLC 参数 | `parameter_base/sllc_d2d_common.toml`、`parameter_base/sllc_d2u_common.toml` |
| 3DIO 参数 | `parameter_base/3Dio.cfg` |
| HHA 参数 | `parameter_AI_bottom/hha.conf` |
| L2Buf 参数 | `parameter_AI_bottom/L2Buf.csv`（实例用）与 `parameter_base/L2Buf.csv` |
| 时钟/flit | `parameter_AI_bottom/TopologyAndIDMap.cfg`、`parameter_AI_top/TopologyAndIDMap.cfg` |

---

## 5. 与现有文档的关系

- `bottom_die_noc_topology_en.svg`（参考图，未跟踪）：其 **840 CS / 192 RBRG / 235 dev / 192 rbrg / 840 cs / 48 fp3d** 与本配置基本吻合，但：
  - 3DIO 面板把 H/V 端口按相邻索引混用了（本配置 H/V 是 `0x100+i` / `0x101+i`，同一 i）；
  - D2U 只画了 0x20–0x29 的 10 个（本配置 16 个 D2U 设备 ID，其中 10 个有外部链路）；
  - label 形如 `0x21@18D/16 ->IO14` 存在 CS/端口歧义。
  本文与 SVG 以 `manyring.csv` / `daw.cfg` 为准，不照抄参考图编号。
- `NOC_TRACE_TOPOLOGY_LINK_MODEL_zh.md`（如存在）关注 flit trace 观测；本文关注静态复现 + 机制，可互相校验（RBRG 事件落在 `ConnectPoint` 端点、die0/die7 的 28 环活动等）。
- `arch_site/docs/overview_zh.md` 提供节点参数摘要，但其拓扑图是简化视图，不能替代本文的 28 环/1x2 Bridge/ConnectPoint 细节；且其 H/V 命名与配置相反（见 §14-1）。
- `arch_site/data/floorplan.js` 的物理版图位置不是 ESL 模型的一部分；本文只复现逻辑拓扑。

## 6. 复现命令（可选）

拓扑数字可由配置直接复算，不依赖仿真。若要在仿真中验证：

```bash
cd /home/luke/NPU_model/esl/TOP/top_Davinci/export_dv200_12top_2bot
LD_LIBRARY_PATH=$PWD/../lib ./sim 10
# 期望日志出现: whole system exit at cycles : 10
# bottom（die0/die7）还应出现: D2U Xbar instantiated: 8 l0Xbar + 4 l1Xbar for die <id>
```

SVG 复算：用 Python 读取 `manyring.csv`（`ConnectDev/ConnectPoint`）、`Network_parameter*.csv`（`CS_NUM/Link`）、`daw.cfg`（`3Dio_link_connect` 等），
按 §3 的顺序展开；本文所有计数均由该脚本生成并核对（见 §15）。

本机实测（`sim 2`，在 `/tmp` 的导出副本中运行，避免污染仓库的 log）：日志出现
`whole system exit at cycles : 2`，且 die0、die7 各打印一次 `D2U Xbar instantiated: 8 l0Xbar + 4 l1Xbar`，与 §8.7 的 8 L0 + 4 L1 一致。

---

*本文基于 `export_dv200_12top_2bot` 的配置与 `esl/MODEL/Ring` 源码整理，范围限定为 die0–die6（1× AI_BOTTOM_DIE + 6× AI_TOP_DIE）；die7–die13 为复制，不展开。*
## 7. AI_TOP_DIE 拓扑（die1–die6）

6 颗 top die **结构完全相同**，下表适用于 die1–die6 的每一颗。

### 7.1 基本参数

| 项 | 值 | 证据 |
|---|---|---|
| ring 数 | 2（ring0、ring1），`Hring_cnt 2`（两个都算 H-Ring） | 【配置】`parameter_AI_top/ring_cfg/manyring.csv` 头部 |
| 每 ring CS | 21（CS0–CS20），FullRing | 【配置】`Network_parameter0/1.csv` 的 `CS_NUM 21` |
| 每 ring Link | 21 条，首尾闭合；每跳 latency 1–3（闭合边为 2；`Link` 第 4 列在闭合边为 0） | 同上 |
| 每 ring NI | 18：10 AIC + 8 COC | 【配置】`manyring.csv` 的 36 个 `ConnectDev` |
| 子通道 | req 1 / rsp 2 / snp 1 / dat 2 | 【配置】`manyring.csv` |
| NoC 时钟 | 2.5 GHz | 【配置】`parameter_AI_top/TopologyAndIDMap.cfg` 的 `noc_clk_frequency 2.5` |
| flit 最小尺寸 | `ai_flit_min_size 64`（noai 64） | 同上 |
| 特殊 CS | CS9 = RBIST、CS10 = MN、CS20 = DISP（无 `ConnectDev`，保留空 CS） | 【配置】`manyring.csv` 注释 |

### 7.2 ring0 / ring1 设备挂接（逐 CS）

| ring | CS | 设备 | 端口 ID | 说明 |
|---:|---:|---|---|---|
| 0 | 0 | AIC | 0x0 | 10 个 AIC 端口之一（5 个 AIC 核 × 2 port） |
| 0 | 1 | COC | 0x40 | 8 个 COC ring 端口之一（每 COC 2 个 ring port） |
| 0 | 2 | AIC | 0x2 | 10 个 AIC 端口之一（5 个 AIC 核 × 2 port） |
| 0 | 3 | COC | 0x42 | 8 个 COC ring 端口之一（每 COC 2 个 ring port） |
| 0 | 4 | AIC | 0x4 | 10 个 AIC 端口之一（5 个 AIC 核 × 2 port） |
| 0 | 5 | COC | 0x44 | 8 个 COC ring 端口之一（每 COC 2 个 ring port） |
| 0 | 6 | AIC | 0x6 | 10 个 AIC 端口之一（5 个 AIC 核 × 2 port） |
| 0 | 7 | COC | 0x46 | 8 个 COC ring 端口之一（每 COC 2 个 ring port） |
| 0 | 8 | AIC | 0x8 | 10 个 AIC 端口之一（5 个 AIC 核 × 2 port） |
| 0 | 11 | AIC | 0xa | 10 个 AIC 端口之一（5 个 AIC 核 × 2 port） |
| 0 | 12 | COC | 0x48 | 8 个 COC ring 端口之一（每 COC 2 个 ring port） |
| 0 | 13 | AIC | 0xc | 10 个 AIC 端口之一（5 个 AIC 核 × 2 port） |
| 0 | 14 | COC | 0x4a | 8 个 COC ring 端口之一（每 COC 2 个 ring port） |
| 0 | 15 | AIC | 0xe | 10 个 AIC 端口之一（5 个 AIC 核 × 2 port） |
| 0 | 16 | COC | 0x4c | 8 个 COC ring 端口之一（每 COC 2 个 ring port） |
| 0 | 17 | AIC | 0x10 | 10 个 AIC 端口之一（5 个 AIC 核 × 2 port） |
| 0 | 18 | COC | 0x4e | 8 个 COC ring 端口之一（每 COC 2 个 ring port） |
| 0 | 19 | AIC | 0x12 | 10 个 AIC 端口之一（5 个 AIC 核 × 2 port） |
| 1 | 0 | AIC | 0x0 | 10 个 AIC 端口之一（5 个 AIC 核 × 2 port） |
| 1 | 1 | COC | 0x40 | 8 个 COC ring 端口之一（每 COC 2 个 ring port） |
| 1 | 2 | AIC | 0x2 | 10 个 AIC 端口之一（5 个 AIC 核 × 2 port） |
| 1 | 3 | COC | 0x42 | 8 个 COC ring 端口之一（每 COC 2 个 ring port） |
| 1 | 4 | AIC | 0x4 | 10 个 AIC 端口之一（5 个 AIC 核 × 2 port） |
| 1 | 5 | COC | 0x44 | 8 个 COC ring 端口之一（每 COC 2 个 ring port） |
| 1 | 6 | AIC | 0x6 | 10 个 AIC 端口之一（5 个 AIC 核 × 2 port） |
| 1 | 7 | COC | 0x46 | 8 个 COC ring 端口之一（每 COC 2 个 ring port） |
| 1 | 8 | AIC | 0x8 | 10 个 AIC 端口之一（5 个 AIC 核 × 2 port） |
| 1 | 11 | AIC | 0xa | 10 个 AIC 端口之一（5 个 AIC 核 × 2 port） |
| 1 | 12 | COC | 0x48 | 8 个 COC ring 端口之一（每 COC 2 个 ring port） |
| 1 | 13 | AIC | 0xc | 10 个 AIC 端口之一（5 个 AIC 核 × 2 port） |
| 1 | 14 | COC | 0x4a | 8 个 COC ring 端口之一（每 COC 2 个 ring port） |
| 1 | 15 | AIC | 0xe | 10 个 AIC 端口之一（5 个 AIC 核 × 2 port） |
| 1 | 16 | COC | 0x4c | 8 个 COC ring 端口之一（每 COC 2 个 ring port） |
| 1 | 17 | AIC | 0x10 | 10 个 AIC 端口之一（5 个 AIC 核 × 2 port） |
| 1 | 18 | COC | 0x4e | 8 个 COC ring 端口之一（每 COC 2 个 ring port） |
| 1 | 19 | AIC | 0x12 | 10 个 AIC 端口之一（5 个 AIC 核 × 2 port） |

| 项 | 值 |
|---|---|
| AIC 核数 | `ai_core_port_list` 20 个端口 / `port_cnt_per_aic 2` = **10 个 AIC 核 / top die** |
| COC 数 | 16 个 ring 端口 / 每 COC 2 个 = **8 个 COC / top die** |
| 奇数/偶数端口 | 偶端口（0x0,0x2,…）在 ring0；奇端口（0x1,0x3,…）在 ring1 |
| `portIdGroup` | 0..7：`0x40/0x41`、`0x42/0x43`、…、`0x4e/0x4f` 各成一组（每组的两个 COC 端口分别在 ring0/ring1） |

### 7.3 top die 的 3DIO 接口（经 COC `IO_PORT`）

- top die 的 `manyring.csv` **没有 3DIO**：top 侧 3DIO 是 `3Dio` 模块的 top 端口，接到 COC 的 `IO_PORT`。
- `parameter_AI_top/daw.cfg`：`3Dio_daw_entry (8, 0x50 0x51 … 0x57)` → 每个 top die **8 个 top 3DIO 端口** 0x50–0x57。
- 每个 top die **8 个 COC**，每 COC 1 个 `IO_PORT`；top 3DIO 端口 0x50+i 对应 COC 组 i（`portIdGroup i` 的两个 COC 端口 `0x40+2i / 0x41+2i`）。
- 因此 top die 的 ring 上只有 AIC 和 COC；3DIO 不占 ring NI。
- 来自 bottom 的 3DIO 链路 i：`top die = 1 + i//8`，`top 3DIO 端口 = 0x50 + (i%8)`，`COC 组 = i%8`（`3Dio_link_connect` 的 `bufId`，实现时把 `bufId` 当 COC 实例下标，见 §14-6）。

【配置】`parameter_AI_top/daw.cfg`；`parameter_AI_top/coalesce_buffer.cfg` 的 `p_ring_port_cnt = 2`、`p_io_port_cnt = 1`、`p_cache_port_cnt = 4`；【代码】`SoC_MD.cpp` 的 3DIO 连接段。

## 8. AI_BOTTOM_DIE 拓扑（die0）

### 8.1 基本参数

| 项 | 值 | 证据 |
|---|---|---|
| ring 数 | 28（die0）；`ring_cnt 28` | 【配置】`parameter_AI_bottom/ring_cfg/manyring.csv` |
| Hring_cnt | 12 → **H-Ring = ring0–11；V-Ring = ring12–27** | 同上；【代码】`TMultiRing.cpp` 的 `isHRing()` |
| 每 ring CS | 逐环见 §8.2；die0 合计 **840** | 【配置】`Network_parameter0..27.csv` |
| 拓扑 | 全部 `FullRing` | 各 `Network_parameter*.csv` |
| 每跳 latency | H 环 dat 2–4 / req 1–4；V 环 dat 1–10 / req 1–8（逐环分布见 §9.2） | 各 `Network_parameter*.csv` |
| 环总时延 `m_oneCycleLatency` | H 各环 80；V12/13 106；V14–25 102；V26/27 108（= 本环全部 Link latency 之和） | `TRingConfig.cpp` |
| 子通道 | req 1 / rsp 2 / snp 1 / dat 2 | 【配置】`manyring.csv` |
| NoC 时钟 | 1.8 GHz | 【配置】`parameter_AI_bottom/TopologyAndIDMap.cfg` 的 `noc_clk_frequency 1.8` |
| flit 最小尺寸 | `ai_flit_min_size 128`（noai 64） | 同上 |
| 路由策略 | `routingStrategy1Hop 2`（总路径最短）；`routingStrategy2Hop 0`（1+3 段最短）；`aic3dioAllTgtEn 1` | 【配置】`manyring.csv` |
| swap 主环 | `swapMainRing 0 1 12 13` | 同上 |

### 8.2 每 ring 的 CS 数与 NI 数

| ring | 类型 | CS 数 | 环上 NI 数 | NI 构成 |
|---:|---|---:|---:|---|
| 0 | H | 25 | 8 | 8 × 3DIO（1x2 的第 1/2 个 NI 在各环） |
| 1 | H | 25 | 8 | 8 × 3DIO（1x2 的第 1/2 个 NI 在各环） |
| 2 | H | 24 | 8 | 8 × 3DIO（1x2 的第 1/2 个 NI 在各环） |
| 3 | H | 24 | 8 | 8 × 3DIO（1x2 的第 1/2 个 NI 在各环） |
| 4 | H | 25 | 8 | 8 × 3DIO（1x2 的第 1/2 个 NI 在各环） |
| 5 | H | 25 | 8 | 8 × 3DIO（1x2 的第 1/2 个 NI 在各环） |
| 6 | H | 24 | 8 | 8 × 3DIO（1x2 的第 1/2 个 NI 在各环） |
| 7 | H | 24 | 8 | 8 × 3DIO（1x2 的第 1/2 个 NI 在各环） |
| 8 | H | 24 | 8 | 8 × 3DIO（1x2 的第 1/2 个 NI 在各环） |
| 9 | H | 24 | 8 | 8 × 3DIO（1x2 的第 1/2 个 NI 在各环） |
| 10 | H | 25 | 8 | 8 × 3DIO（1x2 的第 1/2 个 NI 在各环） |
| 11 | H | 25 | 8 | 8 × 3DIO（1x2 的第 1/2 个 NI 在各环） |
| 12 | V | 37 | 22 | 22（12 HA + 6 3DIO + 2 D2D + 1 D2U + 2 STARS） |
| 13 | V | 37 | 22 | 22（12 HA + 6 3DIO + 2 D2D + 1 D2U + 2 STARS） |
| 14 | V | 33 | 21 | 21（12 HA + 6 3DIO + 2 D2D + 1 D2U） |
| 15 | V | 33 | 21 | 21（12 HA + 6 3DIO + 2 D2D + 1 D2U） |
| 16 | V | 33 | 21 | 21（12 HA + 6 3DIO + 2 D2D + 1 D2U） |
| 17 | V | 33 | 21 | 21（12 HA + 6 3DIO + 2 D2D + 1 D2U） |
| 18 | V | 33 | 21 | 21（12 HA + 6 3DIO + 2 D2D + 1 D2U） |
| 19 | V | 33 | 21 | 21（12 HA + 6 3DIO + 2 D2D + 1 D2U） |
| 20 | V | 33 | 21 | 21（12 HA + 6 3DIO + 2 D2D + 1 D2U） |
| 21 | V | 33 | 21 | 21（12 HA + 6 3DIO + 2 D2D + 1 D2U） |
| 22 | V | 33 | 21 | 21（12 HA + 6 3DIO + 2 D2D + 1 D2U） |
| 23 | V | 33 | 21 | 21（12 HA + 6 3DIO + 2 D2D + 1 D2U） |
| 24 | V | 33 | 21 | 21（12 HA + 6 3DIO + 2 D2D + 1 D2U） |
| 25 | V | 33 | 21 | 21（12 HA + 6 3DIO + 2 D2D + 1 D2U） |
| 26 | V | 38 | 21 | 21（12 HA + 6 3DIO + 2 D2D + 1 D2U） |
| 27 | V | 38 | 21 | 21（12 HA + 6 3DIO + 2 D2D + 1 D2U） |

合计：H 环 12×8 = 96 NI；V 环 16×21 + 2（STARS，在 V12/V13 CS4）= 338 NI；**die0 共 434 NI**。

> 口径：`NI 数` 是“设备挂到该环的 ring NI 个数”。1x2 Bridge 的两个 NI 分属环对的两条 ring，所以每个环各算 1 个；STARS 的两个 NI 分别在 V12 与 V13 的 CS4。
> 全部 840 CS 中只有 434 个 CS 位置挂了 NI，其余为空 CS。

【配置】`manyring.csv`（`ConnectDev` 展开）；`Network_parameter*.csv` 的 `CS_NUM`。

### 8.3 设备总量与挂接方式

| 设备类型 | 设备 ID 数 | Bridge | 挂接 ring | 说明 |
|---|---:|---|---|---|
| 3DIO | 96（= 48 条链路 × 2 个 ID） | 96 × 1x2 | `0x100+i` → H 环对 (0,1)…(10,11)；`0x101+i` → V 环对 (12,13)…(26,27) | 每条 3DIO 链路 i 在 bottom 侧共 4 个 ring NI（2 H + 2 V） |
| HA | 96 | 96 × 1x2 | V 环对 (12,13)…(26,27) | 每个 ID 两个 NI，接同一 V 环对的同一 CS |
| D2D_SLLC | 32 | 32 × 1x1 | V 环 12–27 | 每 V 环 2 个：CS0 和 CS32/36/37 |
| D2U_SLLC | 16 | 16 × 1x1 | V 环 12–27 | 每 V 环 1 个 |
| STARS | 1 | 1 × 1x2 | V12/V13 CS4 | 端口 0x280 |

【配置】`manyring.csv`；`parameter_AI_bottom/TopologyAndIDMap.cfg` 的 `stars_port_id 0x280`、`ts_port_id 0x488`。

### 8.4 HA 挂接（96 个 ID，8 个 V-ring 对）

每个 HA 是 1x2：两个 NI 位于同一 V 环对（`2k / 2k+1`）的同一 CS。下表由 `manyring.csv` 的 96 个 HA `ConnectDev` 行生成（每 V 环对 12 个，**ID 顺序 ≠ CS 顺序**）。

| HA ID 范围 | V ring 对 | CS（按 V 环对去重，升序） | 特殊路由 |
|---|---|---|---|
| 0x200–0x20b | 12/13 | 5, 6, 7, 12, 13, 17, 23, 24, 25, 30, 31, 35 | 0x205 用 `port_ha_special_routing.toml` |
| 0x20c–0x217 | 14/15 | 4, 5, 6, 10, 11, 15, 20, 21, 22, 26, 27, 31 | 0x211 特殊 |
| 0x218–0x223 | 16/17 | 4, 5, 6, 10, 11, 15, 20, 21, 22, 26, 27, 31 | 0x21d 特殊 |
| 0x224–0x22f | 18/19 | 4, 5, 6, 10, 11, 15, 20, 21, 22, 26, 27, 31 | 0x229 特殊 |
| 0x230–0x23b | 20/21 | 1, 5, 6, 10, 11, 12, 17, 21, 22, 26, 27, 28 | 0x23b 特殊 |
| 0x23c–0x247 | 22/23 | 1, 5, 6, 10, 11, 12, 17, 21, 22, 26, 27, 28 | 0x247 特殊 |
| 0x248–0x253 | 24/25 | 1, 5, 6, 10, 11, 12, 17, 21, 22, 26, 27, 28 | 0x253 特殊 |
| 0x254–0x25f | 26/27 | 1, 5, 6, 11, 12, 13, 19, 23, 24, 29, 30, 31 | 0x25f 特殊 |

精确到单个 HA 的挂接（`manyring.csv` 已对每个 HA 的 8 个 NI 列逐项写全，实现时直接读行，不要用公式重排）：`ConnectDev HA <id> 12 L0 12 L1 12 L2 12 L3 13 L0 13 L1 13 L2 13 L3`，即该 ID 在第 1 组 CS 列表（本表第 3 列，如 0x200–0x20b 组的 `5`）上挂 ring `2g+12` 的 4 个 NI，在**同一 CS** 上挂 ring `2g+13` 的 4 个 NI；`j` 就是该组 12 个 ID 的升序下标。示例：0x200→(12,5)×4+(13,5)×4，0x20b→(12,23)×4+(13,23)×4。

【配置】`manyring.csv` 的 HA `ConnectDev` 行。

> HHA 实例数：`daw.cfg` 的 `Cube_DAW_entry` 列 188 个 HHA 设备（96 个 `0x200–0x25f` + 92 个 `0x702xx`），`hha.conf` 注释 “12 DHA, 3 L2Buf per DHA”；ring 上只有 96 个 HA 端口。见 §14-3。

### 8.5 3DIO 挂接（48 条链路/die；每条 4 个 bottom NI + 1 个 top 端口）

**编号规则（必须按此实现，参考 SVG 的 `fp3d` 面板不能照抄）**：
- 3DIO 链路索引 `i`（0..47）在 bottom 侧对应两个 3DIO 设备 ID：**`0x100+i`（H 端口，1x2）** 与 **`0x101+i`（V 端口，1x2）**。
- `manyring.csv` 给的是设备 ID（`0x100+i` / `0x101+i`）的挂接 CS；两者 CS 一般不同，不要假设同 CS。
- `3Dio_link_connect` 的 `tgtIoId` 是 **top 3DIO 端口序号 0..7**（不是 0x50+ 的绝对端口号）。
- top 侧：die `1+i//8`，top 3DIO 端口 `0x50+i%8`，COC 组 `i%8`。

| i | bottom H 设备 / 端口 | H ring @CS | bottom V 设备 / 端口 | V ring @CS | top die | top 3DIO 端口 | COC 组 |
|---:|---|---|---|---|---:|---|---:|
| 0 | 0x100 | 0 @ CS24 | 0x101 | 13 @ CS15 | 1 | 0x50 | 0 |
| 1 | 0x101 | 12 @ CS15 | 0x102 | 1 @ CS1 | 1 | 0x51 | 1 |
| 2 | 0x102 | 0 @ CS1 | 0x103 | 15 @ CS13 | 1 | 0x52 | 2 |
| 3 | 0x103 | 14 @ CS13 | 0x104 | 1 @ CS21 | 1 | 0x53 | 3 |
| 4 | 0x104 | 0 @ CS21 | 0x105 | 17 @ CS13 | 1 | 0x54 | 4 |
| 5 | 0x105 | 16 @ CS13 | 0x106 | 1 @ CS4 | 1 | 0x55 | 5 |
| 6 | 0x106 | 0 @ CS4 | 0x107 | 19 @ CS13 | 1 | 0x56 | 6 |
| 7 | 0x107 | 18 @ CS13 | 0x108 | 3 @ CS19 | 1 | 0x57 | 7 |
| 8 | 0x108 | 2 @ CS19 | 0x109 | 19 @ CS18 | 2 | 0x50 | 0 |
| 9 | 0x109 | 18 @ CS18 | 0x10a | 3 @ CS3 | 2 | 0x51 | 1 |
| 10 | 0x10a | 2 @ CS3 | 0x10b | 17 @ CS18 | 2 | 0x52 | 2 |
| 11 | 0x10b | 16 @ CS18 | 0x10c | 3 @ CS22 | 2 | 0x53 | 3 |
| 12 | 0x10c | 2 @ CS22 | 0x10d | 15 @ CS18 | 2 | 0x54 | 4 |
| 13 | 0x10d | 14 @ CS18 | 0x10e | 3 @ CS0 | 2 | 0x55 | 5 |
| 14 | 0x10e | 2 @ CS0 | 0x10f | 13 @ CS20 | 2 | 0x56 | 6 |
| 15 | 0x10f | 12 @ CS20 | 0x110 | 5 @ CS24 | 2 | 0x57 | 7 |
| 16 | 0x110 | 4 @ CS24 | 0x111 | 13 @ CS9 | 3 | 0x50 | 0 |
| 17 | 0x111 | 12 @ CS9 | 0x112 | 5 @ CS1 | 3 | 0x51 | 1 |
| 18 | 0x112 | 4 @ CS1 | 0x113 | 15 @ CS8 | 3 | 0x52 | 2 |
| 19 | 0x113 | 14 @ CS8 | 0x114 | 5 @ CS21 | 3 | 0x53 | 3 |
| 20 | 0x114 | 4 @ CS21 | 0x115 | 17 @ CS8 | 3 | 0x54 | 4 |
| 21 | 0x115 | 16 @ CS8 | 0x116 | 5 @ CS4 | 3 | 0x55 | 5 |
| 22 | 0x116 | 4 @ CS4 | 0x117 | 19 @ CS8 | 3 | 0x56 | 6 |
| 23 | 0x117 | 18 @ CS8 | 0x118 | 7 @ CS19 | 3 | 0x57 | 7 |
| 24 | 0x118 | 6 @ CS19 | 0x119 | 19 @ CS24 | 4 | 0x50 | 0 |
| 25 | 0x119 | 18 @ CS24 | 0x11a | 7 @ CS3 | 4 | 0x51 | 1 |
| 26 | 0x11a | 6 @ CS3 | 0x11b | 17 @ CS24 | 4 | 0x52 | 2 |
| 27 | 0x11b | 16 @ CS24 | 0x11c | 7 @ CS22 | 4 | 0x53 | 3 |
| 28 | 0x11c | 6 @ CS22 | 0x11d | 15 @ CS24 | 4 | 0x54 | 4 |
| 29 | 0x11d | 14 @ CS24 | 0x11e | 7 @ CS0 | 4 | 0x55 | 5 |
| 30 | 0x11e | 6 @ CS0 | 0x11f | 13 @ CS27 | 4 | 0x56 | 6 |
| 31 | 0x11f | 12 @ CS27 | 0x120 | 9 @ CS23 | 4 | 0x57 | 7 |
| 32 | 0x120 | 8 @ CS23 | 0x121 | 13 @ CS2 | 5 | 0x50 | 0 |
| 33 | 0x121 | 12 @ CS2 | 0x122 | 9 @ CS1 | 5 | 0x51 | 1 |
| 34 | 0x122 | 8 @ CS1 | 0x123 | 15 @ CS2 | 5 | 0x52 | 2 |
| 35 | 0x123 | 14 @ CS2 | 0x124 | 9 @ CS20 | 5 | 0x53 | 3 |
| 36 | 0x124 | 8 @ CS20 | 0x125 | 17 @ CS2 | 5 | 0x54 | 4 |
| 37 | 0x125 | 16 @ CS2 | 0x126 | 9 @ CS4 | 5 | 0x55 | 5 |
| 38 | 0x126 | 8 @ CS4 | 0x127 | 19 @ CS2 | 5 | 0x56 | 6 |
| 39 | 0x127 | 18 @ CS2 | 0x128 | 11 @ CS20 | 5 | 0x57 | 7 |
| 40 | 0x128 | 10 @ CS20 | 0x129 | 19 @ CS29 | 6 | 0x50 | 0 |
| 41 | 0x129 | 18 @ CS29 | 0x12a | 11 @ CS3 | 6 | 0x51 | 1 |
| 42 | 0x12a | 10 @ CS3 | 0x12b | 17 @ CS29 | 6 | 0x52 | 2 |
| 43 | 0x12b | 16 @ CS29 | 0x12c | 11 @ CS23 | 6 | 0x53 | 3 |
| 44 | 0x12c | 10 @ CS23 | 0x12d | 15 @ CS29 | 6 | 0x54 | 4 |
| 45 | 0x12d | 14 @ CS29 | 0x12e | 11 @ CS0 | 6 | 0x55 | 5 |
| 46 | 0x12e | 10 @ CS0 | 0x12f | 13 @ CS33 | 6 | 0x56 | 6 |
| 47 | 0x12f | 12 @ CS33 | 0x130 | 3 @ CS12 | 6 | 0x57 | 7 |

【配置】`manyring.csv`（3DIO `ConnectDev`）；`daw.cfg` 的 `3Dio_daw_entry` / `3Dio_link_connect`。

### 8.6 D2D SLLC（die0 ↔ die7，28 条；die7 为复制）

die0 有 32 个 D2D_SLLC ID（`0x00–0x1f`），8 个 V 环对 × 每对 4 个（V12/13 与 V26/27 在 CS0+CS36/37，其余在 CS0+CS32）。
**PG（power-gated / 不建 1x1 bridge）**：die0 的 `sllc_d2d_pg_list 0 0 8 16 24` → 十进制 0/8/16/24，即 `0x00/0x08/0x10/0x18`；参考图中写作 `0x00/0x08/0x16/0x24` 是“十进制误按十六进制打印”，**不要照抄**（见 §14-8）。
实际建链 28 条：源端为 die0 的 `0x01–0x07, 0x09–0x0f, 0x11–0x17, 0x19–0x1f`（4 个 PG 的源端不建链）；对端为 **die7 的 SLLC `31 − i`**（`daw.cfg` 的 `tgtSllcId` 列写 31−i，`tgtSllcPortId` 列写 31；端口号与 SLLC 编号在本导出相等）。die7 的 PG 是 `4/12/20/28`，所以 `0x04, 0x0c, 0x14, 0x1c` 这 4 条链路指向 die7 的 PG SLLC——本模型仍然建立（是否硬件上等价于不通需确认，见 §14-8）。行格式：`sllc_d2d_link_connect srcDie srcSllc srcPort tgtDie tgtSllc tgtPort`（行内 die 0/1 是物理 die id：die0/die7）。

| SLLC id | 挂接（V ring @CS） | 对端 die7 SLLC | 所属 Xbar（sllc//2 = k） |
|---|---|---|---|
| 0x00 | V12 @ CS0 | — (PG/无链路) | k=0（lport0） |
| 0x01 | V12 @ CS36 | 0x1f | k=0（lport1） |
| 0x02 | V13 @ CS0 | 0x1e | k=1（lport0） |
| 0x03 | V13 @ CS36 | 0x1d | k=1（lport1） |
| 0x04 | V14 @ CS0 | 0x1b | k=2（lport0） |
| 0x05 | V14 @ CS32 | 0x1a | k=2（lport1） |
| 0x06 | V15 @ CS0 | 0x19 | k=3（lport0） |
| 0x07 | V15 @ CS32 | 0x18 | k=3（lport1） |
| 0x08 | V16 @ CS0 | — (PG/无链路) | k=4（lport0） |
| 0x09 | V16 @ CS32 | 0x17 | k=4（lport1） |
| 0x0a | V17 @ CS0 | 0x16 | k=5（lport0） |
| 0x0b | V17 @ CS32 | 0x15 | k=5（lport1） |
| 0x0c | V18 @ CS0 | 0x13 | k=6（lport0） |
| 0x0d | V18 @ CS32 | 0x12 | k=6（lport1） |
| 0x0e | V19 @ CS0 | 0x11 | k=7（lport0） |
| 0x0f | V19 @ CS32 | 0x10 | k=7（lport1） |
| 0x10 | V20 @ CS0 | — (PG/无链路) | k=8（lport0） |
| 0x11 | V20 @ CS32 | 0x0f | k=8（lport1） |
| 0x12 | V21 @ CS0 | 0x0e | k=9（lport0） |
| 0x13 | V21 @ CS32 | 0x0d | k=9（lport1） |
| 0x14 | V22 @ CS0 | 0x0b | k=10（lport0） |
| 0x15 | V22 @ CS32 | 0x0a | k=10（lport1） |
| 0x16 | V23 @ CS0 | 0x09 | k=11（lport0） |
| 0x17 | V23 @ CS32 | 0x08 | k=11（lport1） |
| 0x18 | V24 @ CS0 | — (PG/无链路) | k=12（lport0） |
| 0x19 | V24 @ CS32 | 0x07 | k=12（lport1） |
| 0x1a | V25 @ CS0 | 0x06 | k=13（lport0） |
| 0x1b | V25 @ CS32 | 0x05 | k=13（lport1） |
| 0x1c | V26 @ CS0 | 0x03 | k=14（lport0） |
| 0x1d | V26 @ CS37 | 0x02 | k=14（lport1） |
| 0x1e | V27 @ CS0 | 0x01 | k=15（lport0） |
| 0x1f | V27 @ CS37 | 0x00 | k=15（lport1） |

D2D Xbar（`sllc_d2d_xbar true`，`sllc_d2d_xbar_merge false`）：每 2 个相邻 SLLC 进 1 个 NIXbar，**16 个 2 输入 × 2 输出 NIXbar**：
- `sllc 2k → NIXbar k lport0`，`sllc 2k+1 → lport1`；`rport2/rport3` 接 ring（`nixbar_common.toml`：2 in / 2 out，share buf 16，private 1，latency 1）。
- 若某 xbar 的两个 SLLC 之一是 PG，`SoC.cpp` 会选用 `nixbar_dis_rport0/1.toml`（对应 rport 关闭）；bottom 本导出中 PG 编号 0/8/16/24 会触发 `nixbar_dis_rport*` 选择（见 §14-14）。

### 8.7 D2U SLLC（die0 → IO14，配置 10 条，本导出未实例化）

die0 有 16 个 D2U_SLLC ring NI（`0x20–0x2f`），每 V 环 1 个，全部存在：

| V ring | D2U id | ring/CS | 外部链路 |
|---:|---|---|---|
| 12 | 0x20 | V12 @ CS18 | — (no ext link) |

**top 3DIO ↔ bottom 3DIO 链路（die1 的 8 条）**：bottom 每条链路索引 i 占两个设备：H 设备 `0x100+i`（H 环对 Xbar）与 V 设备 `0x101+i`（V 环对 Xbar）；top 侧 `tgtIoId = i%8`，因此 top 端口 `0x50+q` 同时对应 bottom 的 i=q 与 i=8+q 两条链路。下表是 die1（q=0..7：H 列取 0x100+q、V 列取 0x101+q，末列取 i=8+q）；die2–6 按 `i=8×(die-1)+q` 查下文 4.5 的 48 行表。

| top 端口 | H 设备 / H 环@CS（i=q） | V 设备 / V 环@CS（i=q） | 另一条 bottom 链路（i=8+q） |
|---|---|---|---|
| 0x50+0 | 0x100 / H0 CS24 | 0x101 / V13 CS15 | i=8：0x108 / H2 CS19；0x109 / V19 CS18 |
| 0x50+1 | 0x102 / H0 CS1 | 0x103 / V15 CS13 | i=9：0x109 / H18 CS18；0x10a / V3 CS3 |
| 0x50+2 | 0x104 / H0 CS21 | 0x105 / V17 CS13 | i=10：0x10a / H2 CS3；0x10b / V17 CS18 |
| 0x50+3 | 0x106 / H0 CS4 | 0x107 / V19 CS13 | i=11：0x10b / H16 CS18；0x10c / V3 CS22 |
| 0x50+4 | 0x108 / H2 CS19 | 0x109 / V19 CS18 | i=12：0x10c / H2 CS22；0x10d / V15 CS18 |
| 0x50+5 | 0x10a / H2 CS3 | 0x10b / V17 CS18 | i=13：0x10d / H14 CS18；0x10e / V3 CS0 |
| 0x50+6 | 0x10c / H2 CS22 | 0x10d / V15 CS18 | i=14：0x10e / H2 CS0；0x10f / V13 CS20 |
| 0x50+7 | 0x10e / H2 CS0 | 0x10f / V13 CS20 | i=15：0x10f / H12 CS20；0x110 / V5 CS24 |
| 13 | 0x21 | V13 @ CS18 | IO14 sllc 1（tgtPort 1） |
| 14 | 0x22 | V14 @ CS16 | IO14 sllc 2（tgtPort 2） |
| 15 | 0x23 | V15 @ CS16 | IO14 sllc 3（tgtPort 3） |
| 16 | 0x24 | V16 @ CS16 | IO14 sllc 4（tgtPort 4） |
| 17 | 0x25 | V17 @ CS16 | IO14 sllc 5（tgtPort 5） |
| 18 | 0x26 | V18 @ CS16 | — (no ext link) |
| 19 | 0x27 | V19 @ CS16 | IO14 sllc 7（tgtPort 7） |
| 20 | 0x28 | V20 @ CS16 | IO14 sllc 8（tgtPort 8） |
| 21 | 0x29 | V21 @ CS16 | IO14 sllc 9（tgtPort 9） |
| 22 | 0x2a | V22 @ CS16 | IO14 sllc 10（tgtPort 10） |
| 23 | 0x2b | V23 @ CS16 | IO14 sllc 11（tgtPort 11） |
| 24 | 0x2c | V24 @ CS16 | — (no ext link) |
| 25 | 0x2d | V25 @ CS16 | — (no ext link) |
| 26 | 0x2e | V26 @ CS18 | — (no ext link) |
| 27 | 0x2f | V27 @ CS18 | — (no ext link) |

| die0 D2U id | ring/CS | IO14 D2U（未实例化） |
|---|---|---|
| 0x21 | V13 @ CS18 | IO14 sllc 1（tgtPort 1） |
| 0x22 | V14 @ CS16 | IO14 sllc 2（tgtPort 2） |
| 0x23 | V15 @ CS16 | IO14 sllc 3（tgtPort 3） |
| 0x24 | V16 @ CS16 | IO14 sllc 4（tgtPort 4） |
| 0x25 | V17 @ CS16 | IO14 sllc 5（tgtPort 5） |
| 0x27 | V19 @ CS16 | IO14 sllc 7（tgtPort 7） |
| 0x28 | V20 @ CS16 | IO14 sllc 8（tgtPort 8） |
| 0x29 | V21 @ CS16 | IO14 sllc 9（tgtPort 9） |
| 0x2a | V22 @ CS16 | IO14 sllc 10（tgtPort 10） |
| 0x2b | V23 @ CS16 | IO14 sllc 11（tgtPort 11） |

D2U Xbar（`SoC.cpp`，打印 `D2U Xbar instantiated: 8 l0Xbar + 4 l1Xbar`）：
- 16 个 ring 端口按每 3 个 SLLC 一组（`sllc 3g/3g+1/3g+2`，g=0..5），共 6 组；
- 每组 2 个 L0 Xbar（2 in × 2 out）+ 1 个 L1 Xbar（2 in × 1 out，仅当中间 SLLC 非 PG）；
- 本导出 `num_per_die=12` → `d2uGroupNum=4` → 8 个 L0 + 4 个 L1；
- `sllc_d2u_pg_list 0 0 6` → die0 的 PG = sllc 0、6；L0 配置在 `nixbar_d2u_l0_ratio_2_1/1_2/dis_r0/dis_r1` 之间按 PG 选；L1 用 `nixbar_d2u_l1_common/dis_l0/dis_l1`。
- 外部链路：`sllc 1..5,7..11 → IO14 0..9`；IO14 不在 `m_dieArray`，因此 10 条外部链路**本导出不建立**（ring NI + Xbar 仍在）。

### 8.8 ConnectPoint（die0：192 条，每端 6 个 NI、共 2304 个 RBRG NI）

格式：`ConnectPoint srcRing srcCs srcPort dstRing dstCs dstPort srcCfg dstCfg`；本配置 `srcPort = dstPort = UP`，`srcCfg/dstCfg` 成对为 `port_ChangeRing_cc.toml` / `port_ChangeRing_cw.toml`。每个 `(H,V)` 组合 2 条（1 cc + 1 cw）。

完整 192 行（机器可解析）：`H ring, H CS, V ring, V CS, dir`。**行序是“按 H ring 再按 H CS 排序”后的顺序（`H CS` 列不是单调递增，也不是 `manyring.csv` 的行序）**；实现时以每行的 `(H,V,dir)` 三元组为准。按此表在两端 CS 的 `UP` 槽各建一个 RBRG NI，并按通道×子通道（6 个）建 6 对。

| # | H ring | H CS | V ring | V CS | dir |
|---:|---:|---:|---:|---:|---|
| 1 | 0 | 0 | 12 | 16 | cc |
| 2 | 0 | 2 | 14 | 17 | cw |
| 3 | 0 | 3 | 16 | 14 | cc |
| 4 | 0 | 5 | 18 | 17 | cw |
| 5 | 0 | 7 | 21 | 18 | cc |
| 6 | 0 | 8 | 23 | 15 | cw |
| 7 | 0 | 10 | 25 | 18 | cc |
| 8 | 0 | 11 | 27 | 17 | cw |
| 9 | 0 | 13 | 27 | 20 | cc |
| 10 | 0 | 15 | 25 | 15 | cw |
| 11 | 0 | 16 | 23 | 18 | cc |
| 12 | 0 | 18 | 21 | 15 | cw |
| 13 | 0 | 19 | 18 | 14 | cc |
| 14 | 0 | 20 | 16 | 17 | cw |
| 15 | 0 | 22 | 14 | 14 | cc |
| 16 | 0 | 23 | 12 | 19 | cw |
| 17 | 1 | 0 | 13 | 16 | cc |
| 18 | 1 | 2 | 15 | 17 | cw |
| 19 | 1 | 3 | 17 | 14 | cc |
| 20 | 1 | 5 | 19 | 17 | cw |
| 21 | 1 | 7 | 20 | 18 | cc |
| 22 | 1 | 8 | 22 | 15 | cw |
| 23 | 1 | 10 | 24 | 18 | cc |
| 24 | 1 | 11 | 26 | 17 | cw |
| 25 | 1 | 13 | 26 | 20 | cc |
| 26 | 1 | 15 | 24 | 15 | cw |
| 27 | 1 | 16 | 22 | 18 | cc |
| 28 | 1 | 18 | 20 | 15 | cw |
| 29 | 1 | 19 | 19 | 14 | cc |
| 30 | 1 | 20 | 17 | 17 | cw |
| 31 | 1 | 22 | 15 | 14 | cc |
| 32 | 1 | 23 | 13 | 19 | cw |
| 33 | 2 | 1 | 13 | 14 | cc |
| 34 | 2 | 2 | 15 | 19 | cw |
| 35 | 2 | 4 | 17 | 12 | cc |
| 36 | 2 | 5 | 19 | 19 | cw |
| 37 | 2 | 6 | 20 | 20 | cc |
| 38 | 2 | 8 | 22 | 13 | cw |
| 39 | 2 | 9 | 24 | 20 | cc |
| 40 | 2 | 11 | 26 | 15 | cw |
| 41 | 2 | 13 | 26 | 22 | cc |
| 42 | 2 | 14 | 24 | 13 | cw |
| 43 | 2 | 16 | 22 | 20 | cc |
| 44 | 2 | 17 | 20 | 13 | cw |
| 45 | 2 | 18 | 19 | 12 | cc |
| 46 | 2 | 20 | 17 | 19 | cw |
| 47 | 2 | 21 | 15 | 12 | cc |
| 48 | 2 | 23 | 13 | 21 | cw |
| 49 | 3 | 1 | 12 | 14 | cc |
| 50 | 3 | 2 | 14 | 19 | cw |
| 51 | 3 | 4 | 16 | 12 | cc |
| 52 | 3 | 5 | 18 | 19 | cw |
| 53 | 3 | 6 | 21 | 20 | cc |
| 54 | 3 | 8 | 23 | 13 | cw |
| 55 | 3 | 9 | 25 | 20 | cc |
| 56 | 3 | 11 | 27 | 15 | cw |
| 57 | 3 | 13 | 27 | 22 | cc |
| 58 | 3 | 14 | 25 | 13 | cw |
| 59 | 3 | 16 | 23 | 20 | cc |
| 60 | 3 | 17 | 21 | 13 | cw |
| 61 | 3 | 18 | 18 | 12 | cc |
| 62 | 3 | 20 | 16 | 19 | cw |
| 63 | 3 | 21 | 14 | 12 | cc |
| 64 | 3 | 23 | 12 | 21 | cw |
| 65 | 4 | 0 | 12 | 10 | cc |
| 66 | 4 | 2 | 14 | 23 | cw |
| 67 | 4 | 3 | 16 | 9 | cc |
| 68 | 4 | 5 | 18 | 23 | cw |
| 69 | 4 | 7 | 21 | 23 | cc |
| 70 | 4 | 8 | 23 | 9 | cw |
| 71 | 4 | 10 | 25 | 23 | cc |
| 72 | 4 | 11 | 27 | 10 | cw |
| 73 | 4 | 13 | 27 | 26 | cc |
| 74 | 4 | 15 | 25 | 9 | cw |
| 75 | 4 | 16 | 23 | 23 | cc |
| 76 | 4 | 18 | 21 | 9 | cw |
| 77 | 4 | 19 | 18 | 9 | cc |
| 78 | 4 | 20 | 16 | 23 | cw |
| 79 | 4 | 22 | 14 | 9 | cc |
| 80 | 4 | 23 | 12 | 26 | cw |
| 81 | 5 | 0 | 13 | 10 | cc |
| 82 | 5 | 2 | 15 | 23 | cw |
| 83 | 5 | 3 | 17 | 9 | cc |
| 84 | 5 | 5 | 19 | 23 | cw |
| 85 | 5 | 7 | 20 | 23 | cc |
| 86 | 5 | 8 | 22 | 9 | cw |
| 87 | 5 | 10 | 24 | 23 | cc |
| 88 | 5 | 11 | 26 | 10 | cw |
| 89 | 5 | 13 | 26 | 26 | cc |
| 90 | 5 | 15 | 24 | 9 | cw |
| 91 | 5 | 16 | 22 | 23 | cc |
| 92 | 5 | 18 | 20 | 9 | cw |
| 93 | 5 | 19 | 19 | 9 | cc |
| 94 | 5 | 20 | 17 | 23 | cw |
| 95 | 5 | 22 | 15 | 9 | cc |
| 96 | 5 | 23 | 13 | 26 | cw |
| 97 | 6 | 1 | 13 | 8 | cc |
| 98 | 6 | 2 | 15 | 25 | cw |
| 99 | 6 | 4 | 17 | 7 | cc |
| 100 | 6 | 5 | 19 | 25 | cw |
| 101 | 6 | 6 | 20 | 25 | cc |
| 102 | 6 | 8 | 22 | 7 | cw |
| 103 | 6 | 9 | 24 | 25 | cc |
| 104 | 6 | 11 | 26 | 8 | cw |
| 105 | 6 | 13 | 26 | 28 | cc |
| 106 | 6 | 14 | 24 | 7 | cw |
| 107 | 6 | 16 | 22 | 25 | cc |
| 108 | 6 | 17 | 20 | 7 | cw |
| 109 | 6 | 18 | 19 | 7 | cc |
| 110 | 6 | 20 | 17 | 25 | cw |
| 111 | 6 | 21 | 15 | 7 | cc |
| 112 | 6 | 23 | 13 | 28 | cw |
| 113 | 7 | 1 | 12 | 8 | cc |
| 114 | 7 | 2 | 14 | 25 | cw |
| 115 | 7 | 4 | 16 | 7 | cc |
| 116 | 7 | 5 | 18 | 25 | cw |
| 117 | 7 | 6 | 21 | 25 | cc |
| 118 | 7 | 8 | 23 | 7 | cw |
| 119 | 7 | 9 | 25 | 25 | cc |
| 120 | 7 | 11 | 27 | 8 | cw |
| 121 | 7 | 13 | 27 | 28 | cc |
| 122 | 7 | 14 | 25 | 7 | cw |
| 123 | 7 | 16 | 23 | 25 | cc |
| 124 | 7 | 17 | 21 | 7 | cw |
| 125 | 7 | 18 | 18 | 7 | cc |
| 126 | 7 | 20 | 16 | 25 | cw |
| 127 | 7 | 21 | 14 | 7 | cc |
| 128 | 7 | 23 | 12 | 28 | cw |
| 129 | 8 | 0 | 12 | 3 | cc |
| 130 | 8 | 2 | 14 | 28 | cw |
| 131 | 8 | 3 | 16 | 3 | cc |
| 132 | 8 | 5 | 18 | 28 | cw |
| 133 | 8 | 6 | 21 | 29 | cc |
| 134 | 8 | 7 | 23 | 4 | cw |
| 135 | 8 | 9 | 25 | 29 | cc |
| 136 | 8 | 10 | 27 | 4 | cw |
| 137 | 8 | 12 | 27 | 33 | cc |
| 138 | 8 | 14 | 25 | 4 | cw |
| 139 | 8 | 15 | 23 | 29 | cc |
| 140 | 8 | 17 | 21 | 4 | cw |
| 141 | 8 | 18 | 18 | 3 | cc |
| 142 | 8 | 19 | 16 | 28 | cw |
| 143 | 8 | 21 | 14 | 3 | cc |
| 144 | 8 | 22 | 12 | 32 | cw |
| 145 | 9 | 0 | 13 | 3 | cc |
| 146 | 9 | 2 | 15 | 28 | cw |
| 147 | 9 | 3 | 17 | 3 | cc |
| 148 | 9 | 5 | 19 | 28 | cw |
| 149 | 9 | 6 | 20 | 29 | cc |
| 150 | 9 | 7 | 22 | 4 | cw |
| 151 | 9 | 9 | 24 | 29 | cc |
| 152 | 9 | 10 | 26 | 4 | cw |
| 153 | 9 | 12 | 26 | 33 | cc |
| 154 | 9 | 14 | 24 | 4 | cw |
| 155 | 9 | 15 | 22 | 29 | cc |
| 156 | 9 | 17 | 20 | 4 | cw |
| 157 | 9 | 18 | 19 | 3 | cc |
| 158 | 9 | 19 | 17 | 28 | cw |
| 159 | 9 | 21 | 15 | 3 | cc |
| 160 | 9 | 22 | 13 | 32 | cw |
| 161 | 10 | 1 | 13 | 1 | cc |
| 162 | 10 | 2 | 15 | 30 | cw |
| 163 | 10 | 4 | 17 | 1 | cc |
| 164 | 10 | 5 | 19 | 30 | cw |
| 165 | 10 | 7 | 20 | 31 | cc |
| 166 | 10 | 9 | 22 | 2 | cw |
| 167 | 10 | 10 | 24 | 31 | cc |
| 168 | 10 | 12 | 26 | 2 | cw |
| 169 | 10 | 14 | 26 | 35 | cc |
| 170 | 10 | 15 | 24 | 2 | cw |
| 171 | 10 | 17 | 22 | 31 | cc |
| 172 | 10 | 18 | 20 | 2 | cw |
| 173 | 10 | 19 | 19 | 1 | cc |
| 174 | 10 | 21 | 17 | 30 | cw |
| 175 | 10 | 22 | 15 | 1 | cc |
| 176 | 10 | 24 | 13 | 34 | cw |
| 177 | 11 | 1 | 12 | 1 | cc |
| 178 | 11 | 2 | 14 | 30 | cw |
| 179 | 11 | 4 | 16 | 1 | cc |
| 180 | 11 | 5 | 18 | 30 | cw |
| 181 | 11 | 7 | 21 | 31 | cc |
| 182 | 11 | 9 | 23 | 2 | cw |
| 183 | 11 | 10 | 25 | 31 | cc |
| 184 | 11 | 12 | 27 | 2 | cw |
| 185 | 11 | 14 | 27 | 35 | cc |
| 186 | 11 | 15 | 25 | 2 | cw |
| 187 | 11 | 17 | 23 | 31 | cc |
| 188 | 11 | 18 | 21 | 2 | cw |
| 189 | 11 | 19 | 18 | 1 | cc |
| 190 | 11 | 21 | 16 | 30 | cw |
| 191 | 11 | 22 | 14 | 1 | cc |
| 192 | 11 | 24 | 12 | 34 | cw |

【配置】`manyring.csv` 的 `ConnectPoint` 段；【代码】`TMultiRing.cpp` 的 `connectNoChiRBRG()` / `setrbrgNI()`。

### 8.9 STARS（die0）

- die0 **1 个 STARS**，端口 `0x280`，1x2：一个 NI 接 V12 CS4，另一个接 V13 CS4（`port_ha.toml`）。
- `ts_port_id 0x488`（TaskScheduler）存在，但 `manyring.csv` 没有它的 `ConnectDev`（见 §14-5）。
- STARS 频率 `stars.conf` 的 `frequency 1.0`；SYSTEM 级 TaskScheduler 为 `taskScheduler_clk_frequency 1.0`。

### 8.10 管理面/其他端口

`parameter_AI_bottom/TopologyAndIDMap.cfg` 还声明了 `l3_tag_port_list 0x290 0x291`、`l3_dat_port_list 0x294 0x295`、`taishan_cluster_num 8`、`taishan_core_id 0..7`，
但没有出现在 `manyring.csv` 的 `ConnectDev` 中 → 本 NoC 拓扑没有它们的 ring NI。见 §14-5。

### 8.11 每个 V 环对的逐 CS 设备表（实现用）

下表按 V 环对列出两种 ring 上同一 CS 集中的设备（两环配置相同；`CS` 列是“去重后的挂接 CS”）：

| V 环对 | CS 数 | 3DIO CS | HA CS | D2D CS | D2U CS | STARS |
|---|---:|---|---|---|---|---|
| 12/13 | 37 | 2,9,15,20,27,33 | 5-7,12-13,17,23-25,30-31,35 | 0,36 | 18 | 4 |
| 14/15 | 33 | 2,8,13,18,24,29 | 4-6,10-11,15,20-22,26-27,31 | 0,32 | 16 | — |
| 16/17 | 33 | 2,8,13,18,24,29 | 4-6,10-11,15,20-22,26-27,31 | 0,32 | 16 | — |
| 18/19 | 33 | 2,8,13,18,24,29 | 4-6,10-11,15,20-22,26-27,31 | 0,32 | 16 | — |
| 20/21 | 33 | 3,8,14,19,24,30 | 1,5-6,10-12,17,21-22,26-28 | 0,32 | 16 | — |
| 22/23 | 33 | 3,8,14,19,24,30 | 1,5-6,10-12,17,21-22,26-28 | 0,32 | 16 | — |
| 24/25 | 33 | 3,8,14,19,24,30 | 1,5-6,10-12,17,21-22,26-28 | 0,32 | 16 | — |
| 26/27 | 38 | 3,9,16,21,27,34 | 1,5-6,11-13,19,23-24,29-31 | 0,37 | 18 | — |

【配置】`manyring.csv`（按 `ConnectDev` 展开、按 ring 去重）。

### 8.12 实现顺序（从空模型重建 die0）

1. 建 28 个 `TRing`，每环 6 个 `TNetwork`（REQ×1、RSP×2、SNP×1、DAT×2），每个 `TNetwork` 下按 `Network_parameter<N>.csv` 建 `CS_NUM` 个 `TCrossStation` 和 `Link` 边（latency 取第 3 列，双向相同）。
2. 按 4.8 建 192 个 `ConnectPoint`：每端每通道×子通道 1 个 `TNetworkInterfaceRbrg`（共 2304），并把两端 `setrbrgNI()` 互指。
3. 按 4.2 的 CS 表建设备 NI（`port_*.toml`）：H 环 96 个 3DIO NI；V 环 12 HA×8 + 6 3DIO×8 + 2 D2D×8 + 1 D2U×8 + STARS 2（V12/13 CS4），共 338。
4. 按 4.3 的 1x2/1x1 规则把 NI 配对成 `TBridge`：3DIO/HA/STARS 为 1x2（挂在环对同 CS 或指定 CS），D2D/D2U 为 1x1（每 V 环独立），再按 `daw.cfg` 建 D2D/D2U Xbar（4.6/4.7）。
5. 读 `manyring.csv` 全局项：`routingStrategy1Hop 2`、`routingStrategy2Hop 0`、`swapMainRing 0 1 12 13`、`aic3dioAllTgtEn 1`，生成 0/1/2-hop 路由。
6. 把 4.5 的 48 条链路接到 top：die `1+i//8`、top 端口 `0x50+i%8`、COC 组 `i%8`。
7. 最后核对 §13 的计数与自检命令，任何一条不符先回查配置解析（不要改表）。

## 9. 性能 setup（频率 / 时延 / 带宽 / 缓冲 / credit）

> 所有数字取自本导出配置；“带宽”一节只给能从配置严格推出的量，容器/总线宽度未在配置中给出的项标为 ⚠️ 列入 §14 待确认项。

### 9.1 时钟与频率比

| 时钟 | bottom die | top die | 来源 |
|---|---:|---:|---|
| NoC `noc_clk_frequency` | **1.8 GHz** | **2.5 GHz** | `TopologyAndIDMap.cfg` |
| NoC 接口 `noc_intf_frequency_ratio` | 1 | 1 | 同上（`m_nocIntfPeriod = m_nocClkPeriod × ratio`，`chi_common.cpp`） |
| AIC | 1.4 GHz | 1.5 GHz | `aic_clk_frequency` |
| AIV | 1.4 GHz | 1.5 GHz | `aiv_clk_frequency` |
| AIC↔ring 比 | 1.0909 | 1 | `aic_to_ring_frequency_ratio` / `ring_to_aic_frequency_ratio` |
| HHA | 1.8 GHz | 2.2 GHz | `hha_clk_frequency` |
| HHA↔ring 比 | 1.0 | 1.0 | `hha_to_ring_frequency_ratio` 等 4 个 |
| L2Buf | 1.8 GHz（bank×3） | 2.2 GHz | `l2b_clk_frequency`、`L2Buf.csv` 的 `bank_frequency_ratio` |
| L2Buf↔ring 比 | 1.0 | 1.0 | `l2_to_ring_frequency_ratio` / `ring_to_l2_frequency_ratio` |
| SLLC（ring 侧） | 1.8 GHz，`sllc_to_ring_frequency_ratio 1.0` | — | `sllc_clk_frequency` |
| 3DIO | 2.5 GHz | 2.5 GHz | `parameter_base/3Dio.cfg` 的 `p_frequency = 2.5` |
| STARS / TaskScheduler | 1.0 GHz | — | `stars.conf` 的 `frequency 1.0`；`taskScheduler_clk_frequency 1.0` |
| HBM DMC | 1.6 GHz | 1.6 GHz | `hbm_dmc_clk_frequency` |
| LPDDR DMC | 2.75 GHz | 2.75 GHz | `lpddr_dmc_clk_frequency` |
| Bailu DMC | 1.05 GHz（bottom） | 0.8 GHz（top） | `bailu_dmc_clk_frequency` |
| L3 / L3D / L3T / CPU | 2.0 GHz | 2.0 GHz | `l3_clk_frequency`、`l3d/l3t_clk_frequency`、`cpu_clk_frequency` |
| SDMAM / SDMAA / DSA | 1.0 / 1.1 / 1.0 GHz | 同 | `sdmam/sdmaa/dsa_clk_frequency` |

### 9.2 每跳链路时延（`Network_parameter<N>.csv` 的 `Link` 第 3 列）

- **dat** 用 `Network_parameter<N>.csv`；**req / snp** 用 `*_Req` / `*_Snp`；本导出 `*_Snp` 与 `*_Req` 逐行相同。**rsp** 没有单独文件（实现建议：与 dat 同用基文件，见 §14-15）。
- 行格式 `Link (CS i p) (CS j q) <latency> <weight>`：第 3 个数是**链路时延（cycle）**；`TRingConfig` 把 A→B 与 B→A 都设为同一 latency。第 4 列不是 latency：bottom 非闭合边为 2–19、闭合边为 0 或 50；top 为 0（3 条）或 1（18 条），见 §14-4。
- 端点：链路时延只含 CS 间传输；进入/离开 ring 另加 NI 的 in/out latency（§9.5）。CS 直通/仲裁不额外计固定周期。

| ring | 类型 | CS/链路 | dat 时延（cycle） | req/snp 时延（cycle） | dat 直方图（值×条数） | 第4列直方图 |
|---:|---|---:|---|---|---|---|
| 0/1, 4/5, 10/11 | H | 25 | 2–4 | 1–4 | 2×1、3×18、4×6 | 3×1、6×13、7×8、9×1、50×2 |
| 2/3, 6/7, 8/9 | H | 24 | 3–5 | 1–4 | 3×17、4×6、5×1 | 6×12、7×8、9×2、50×2 |
| 12/13 | V | 37 | 1–7 | 1–6 | 1×3、2×17、3×8、4×3、5×4、6×1、7×1 | 3×8、4×10、5×5、6×2、7×4、8×2、10×1、11×3、13×2 |
| 14/15 … 24/25 | V | 33 | 1–10 | 1–8 | 1×5、2×15、3×5、4×2、5×1、6×1、7×2、9×1、10×1 | 3×8、4×8、5×7、7×4、10×1、11×1、14×2、19×2 |
| 26/27 | V | 38 | 1–7 | 1–6 | 1×5、2×17、3×6、4×4、5×2、6×3、7×1 | 2×1、3×7、4×11、5×5、6×2、7×4、8×2、9×1、11×3、13×2 |
| top ring0/1（die1–6） | H | 21 | 1–3 | 1–3 | 1×6、2×9、3×6 | 0×3、1×18 |

- H 环按 pair 完全相同（H0/1、H4/5、H10/11 一组；H2/3、H6/7、H8/9 一组）；V 环按 pair 完全相同（V12/13、V14/15 … V24/25、V26/27）。
- **top** 每 ring 21 跳，dat/req 分布相同（直方图 1×6、2×9、3×6；闭合边 latency 2）。
- **穿环延迟**（静态部分，不含排队）：`T_ring(path) = Σ 链路 latency + NI_inLatency(注入) + NI_outLatency(弹出)`；跨环再加 RBRG 的 `inLatency 0 + outLatency 4`（§9.4），RBRG 重算下一环同拍完成。
- 时间单位：bottom NoC 1.8 GHz → 1 cycle ≈ 0.556 ns；top NoC 2.5 GHz → 1 cycle = 0.4 ns；SLLC PHY 侧按 `sllc_phy_clk_GHz`（§9.3）。

### 9.3 带宽与链路字节率

1. **ring 本体**：每个 `TNetwork`（通道×子通道）每方向每周期最多 1 个 flit；每 ring 6 个平面（REQ 1 + RSP 2 + SNP 1 + DAT 2）。
   `BW_plane = f_noc × flit_bytes`（单向，按平面分别计）；配置只给最小粒度 `ai_flit_min_size`（bottom 128 B、noai 64 B；top 64 B），**ring flit 的固定字节数未在配置中给出**，绝对 GB/s 需实现侧确定 flit 宽度。
   NoC 侧名义位率：bottom 1.8 G × 6 平面 = 10.8 G flit/s；top 2.5 G × 6 = 15 G flit/s（单向各平面合计，不含双方向）。
2. **SLLC（D2D/D2U）**：`txPLD` 是**每 SLLC 每拍发送的 PLD 位宽（含 CHI 头/控制/编码，不是净荷）**；名义字节率 = `txPLD / 8 × f_phy`：

| 链路 | PLD 位宽（配置） | PHY 频率 | 名义字节率 |
|---|---:|---:|---:|
| D2D SLLC | `txPLD 769`（Req 159 / Rsp 70 / Snp 159 / Dat 760 / Dat_Compress 608 / Hscb 157 / Seg 152） | 1.8 GHz | ≈ 173.0 GB/s |
| D2U SLLC | `txPLD 240`（Req 161 / Rsp 73 / Snp 161 / Dat 670 / Dat_Compress 560 / Hscb 157 / Seg 40） | 1.67 GHz | ≈ 50.1 GB/s |

   每个 D2D/D2U SLLC 芯片侧有 2 个端口（`[port0, port1]`），`sub_chn_cnt_list` 为 `[[1,2,1,2],[1,2,1,2]]`（D2U 的 UDie 口 SNP=0，DDie 的 SNP0 借 UDie REQ1）。D2D/D2U 的 `txPLD_Dat_Mix_Enable true`：DAT 可与其它通道同拼一个 SLLC flit（D2U 注释为“默认独占”但配置值为 true）；`txPLD_Hscb_Req_Mix_Enable true`：HSCB 优先，再 REQ/SNP RR。
   **有效 CHI 带宽**需要 `T3_SLLC` 拼包/编码模型（§14-17），不能仅由 `txPLD` 得出。
3. **HHA↔L2Buf/DMC**（配置位宽，换算见右列，频率取各自时钟）：

| 接口 | 位宽 | 频率 | 名义字节率 |
|---|---:|---:|---:|
| L2Buf 内部 banks 总线 | `bus_width 512` bit（实例） | 1.8 GHz × `bank_frequency_ratio 3` | ≈ 345.6 GB/s |
| HHA→DMC 数据总线 | `p_dmcDatBusWidthInBit 256` bit | 1.6 GHz（`hbm_dmc_clk_frequency`） | ≈ 51.2 GB/s / DMC；`mbridge_channels 2` |
| 3DIO 跨 die 聚合 | 配置未给位宽（⚠️ 见 §14-20） | 2.5 GHz | 需实现侧给定 |

   L2Buf 的 `rx_dat_buf_capacity 512`（单位配置未注明）、`l2_pipe_depth 12`、`bank_cnt 8`、`bank_group_cnt 2` 决定突发吸收能力，不是直接带宽。
4. **RBRG**：每 NI 每周期 1 flit（`outputBufferDepth 13`、`outLatency 4`），单向吞吐上界 `f_noc × 1 flit/平面`；同 §9.4。
5. **Xbar（NIXbar）**：crossbar 模式，每输入口每周期 1 flit；`xbar_share_buf_depth 16`、`xbar_private_buf_depth 1`、`xbar_share_buf_latency 1`；L0 `right_port_weight [2,1]`（比值 2:1 或 1:2）只决定输出仲裁权重，不改变峰值。
6. **跨频**：bottom 3DIO 2.5 GHz / NoC 1.8 GHz / AIC 1.4 GHz，SLLC PHY 1.8 GHz；通过 Bridge/ NI 的 `*_frequency_ratio`（§9.1）建模，比值为“设备拍 : ring 拍”。`noc_intf_frequency_ratio 1` 表示 CHI 接口与 NoC 同拍。

### 9.4 RBRG（ConnectPoint）带宽

- 每条 CP 每端每通道×子通道 1 个 RBRG NI → 每端 **6 个 NI**；每个 NI 每周期最多 1 个 flit（`outLatency 4`，credit 按 `outputBufferDepth 13`）。
- `port_ChangeRing_cc/cw.toml`：`shareBufferEn=false`（无共享缓冲）、`outputBufferDepth=13`、`inLatency=0`、`outLatency=4`、`maxSplitNum=2`。
- CP 单向理论吞吐 ≈ `f_noc × (req1+rsp2+snp1+dat2)`（按平面分别计），没有额外流水系数；实际受 `l1Swap`/`l2Swap` 与 `cbusy` 影响。

### 9.5 NI 缓冲 / 输入输出时延

| 设备 NI | 配置文件 | shareBuf（req/rsp/snp/dat） | outBuf（req/rsp/snp/dat） | inLat | outLat（req/rsp/snp/dat） | maxSplit |
|---|---|---|---|---|---|---|
| 3DIO | `port_3dio.toml` | 18 / 14 / 18 / 16 | 9 / 9 / 9 / 14 | 2 | 2 / 2 / 2 / 2（common） | 2 / 2 / 2 / 1 |
| 3DIO（AIC 目标概率拒绝） | `port_3dio_prob_reject.toml` | 同 3DIO | 同 3DIO | 2 | 同 3DIO | 同 3DIO |
| HA | `port_ha.toml` | 14（common） | 10 / 6 / 10 / 9 | 2 | 1 / 2 / 1 / 2 | 2 / 2 / 2 / 1 |
| D2D SLLC | `port_sllc_d2d.toml` | 12 / 12 / 12 / 14 | 9 / 9 / 9 / 11 | 1 | 1（common） | 2 / 2 / 2 / 1 |
| D2U SLLC | `port_sllc_d2u.toml` | 12 / 12 / 12 / 14 | 9 / 9 / 9 / 11 | 1 | 1（common） | 2 / 2 / 2 / 1 |
| RBRG（cc/cw） | `port_ChangeRing_cc/cw.toml` | 0（`shareBufferEn=false`） | 13（common） | 0 | 4（common） | 2 / 2 / 2 / 1 |
| AIC | `port_aic.toml` | 13 / 9 / 13 / 11 | 9 / 9 / 9 / 14 | 0 | 1（common） | 2 / 2 / 2 / 1 |
| COC | `port_coc.toml` | 14 / 14 / 14 / 22 | 8（common） | 0 | 1（common） | 1 / 1 / 1 / 1 |

【配置】`parameter_AI_{bottom,top}/ring_cfg/port_*.toml`；【代码】`TPortConfig` 解析与 channel section 覆盖 common 的规则。

### 9.6 ring 缓冲 / 流控参数

| 参数 | bottom | top | 含义 |
|---|---|---|---|
| `m_etagReserveCycle`（`Network_parameter_common.csv`） | **未配置 → 0** | **10** | e-tag 预留窗口（§6.4） |
| `inoutStatWinSize` / `inoutStatWinNum` | 64 / 2 | 64 / 2 | cbusy/统计窗口 = 128 周期 |
| `flowCtrlEgr/IngCreditRate*Water_For_ALLCS` | 未配置 | 36 | 全局流控水线 |
| `flowCtrlPunishMulL1/2/3` | 未配置 | 112 / 96 / 64 | 惩罚乘数 |
| `flowCtrlPunishSubL1/2/3` | 未配置 | -2 / -4 / -8 | 惩罚减量 |
| `flowCtrlRewardAddLo/Hi L1/2/3` | 未配置 | 8/2, 16/4, 32/8 | 奖励增量 |
| `fc_config.csv` | `FlowCtrlEn false`；`ChannelEn false false false true`；`EMaxCredit 1`；`InMaxCredit 4`；`LongDelayThresh 4`；`CsFailed*Windows 64/128` | 同左（top 30 行） | 基于失败计数的 Eject/Inject 反压（默认关） |
| `reservedChangeRingSlot` | false | false | 跨环 slot 预留（不启用） |
| `m_oneCycleLatency`（由拓扑计算） | FullRing：Σ 所有 Link latency（必须为偶数）；HalfRing：Σ 链路 ×2 + 2。本导出全部 FullRing | 同左 | `TRingConfig.cpp`；不可手填 |
| `ejectCbusy`（`port_*.toml`） | 仅 RBRG 开（16/8/8 → 3/2/1） | 同左 | §6.6；3DIO/HA/AIC/COC/SLLC 默认关 |
| `bufCbusyEn` | 全部 false（0.5/0.8/0.9） | 同左 | §6.6 |
| `itagThreshold` | 64（所有 `port_*.toml`） | 64 | i-tag 触发等待拍数（§6.3） |
| `l1SwapOutBufferThLow/High` | 3 / 5 | 3 / 5 | L1 swap 进入/退出（§6.5） |
| `l2SwapDuration` / `l2SwapInOutTh` | 42 / 64 | 42 / 64 | L2 swap 持续周期 / 进入阈值（§6.5） |
| `swapMainRing` | `0 1 12 13` | — | L2 swap 绕行的主环对（H0/1 + V12/13） |
| `l1SwapDirection`（`[dat]`） | cc=0、cw=1；SLLC=2 | — | RBRG 两侧初始换向方向 |

### 9.7 各设备的总线/内部带宽相关参数

| 模块 | 参数（配置） | 含义 |
|---|---|---|
| L2Buf（实例） | `bus_width 512`、`max_req_size 256`、`bank_cnt 8`、`bank_group_cnt 2`、`l2_pipe_depth 12`、`rx_dat_buf_capacity 512`；`bank_frequency_ratio 3` | `parameter_AI_bottom/L2Buf.csv`；bank 频率 = 3× l2b |
| L2Buf（模板） | `bus_width 1024`、`bank_cnt 8`、`bank_group_cnt 4`、`level1_bank_cnt 2` | `parameter_base/L2Buf.csv`；实例以 `parameter_AI_bottom` 为准 |
| HHA | `p_dmcDatBusWidthInBit 256`、`p_pipelineCnt 2`、`p_pipelineDepth 5`、`p_l2_cnt_per_hha 3`、`p_dirSetCntPerL2 512`、`p_l2CacheDirWayCnt 10`、`p_sectorNumPerCacheLine 4` | `hha.conf` |
| SLLC 端口 | 每端口 buffer 8/8/8/8/8（D2D）、8/8/8/16/8（D2U DAT 16）；异步 TX/RX 各 12；初始 credit 64（D2D DAT 68）；ring↔SLLC 各通道 1；`decoderDelay` D2D 0 / D2U 2、`chiCreditDelay 0`、`sioCreditDelay 3`、`sllcToSioeDelay 1`、`sllcCrossSioDelay 8`、`sioeToSllcDelay 1`、`syncLat 3`；`crdRrNum 6`、`idleFlitCrdTh 16`、`tx*CrdTh 2/2/2/1/2` | `parameter_base/sllc_d2d/d2u_common.toml` |
| D2D/D2U Xbar | `mode crossbar`；2 in / 2 out（D2U L1 为 2 in / 1 out）、`xbar_share_buf_depth 16`、`xbar_private_buf_depth 1`、`xbar_share_buf_latency 1`；L0 `right_port_weight [2,1]`（ratio_2_1 / ratio_1_2 两个文件） | `ring_cfg/nixbar_*.toml` |
| SLLC 内部 cbusy | `Cbusy_Sllc_Enable false`；D2D 阈值 Tx Req/RSP/DAT 7/5/2，Rx Req/RSP 23/20/15、Rx DAT 20/16/6；D2U Rx RSP/DAT 8/5/2 | 本导出关闭，仅保留配置 |
| 3DIO | `p_frequency 2.5`、`p_resource_pool_size 2048`、`p_sub_channel_cnt 1,2,1,2`、`p_3dio_has_xbar false`、`p_max_credit2NOC 7` | `parameter_base/3Dio.cfg` |
| COC | `p_ring_port_cnt 2`、`p_io_port_cnt 1`、`p_cache_port_cnt 4` | `parameter_AI_top/coalesce_buffer.cfg` |
| 3DIO 端口 | `shareBufferDepth 18/14/18/16`、`outputBufferDepth 9/9/9/14`、`inLatency 2`、`outLatency 2`、`maxSplitNum 2/2/2/1`、`dualRingRRFlag true` | `port_3dio.toml` |
| HA 端口 | `shareBufferDepth 14`、`inLatency 2`、`outLatency 1/2/1/2`、`outputBufferDepth 10/6/10/9`、`maxSplitNum 2/2/2/1`、`dualRingRRFlag true` | `port_ha.toml` |

### 9.8 可复算的性能公式与数值（两类文件共用同一套数字）

```text
T_link_hop      = Link 第 3 列 (cycle, dat/req/snp 分别取各自文件；rsp 按 dat)
T_ring_loop     = Σ 本环全部 Link latency                      # 静态一圈
T_static(path)  = Σ T_link_hop + NI_inLatency(注入) + NI_outLatency(弹出)
T_rbrg          = RBRG inLatency 0 + outLatency 4             # 每个跨环端口
BW_ring_plane   = f_noc / cycle                               # 1 flit/cycle/平面/方向
BW_sllc_nominal = txPLD_bits × f_phy / 8                      # 含编码，非净荷
```

| 量 | 数值（配置直接算出） | 依据 |
|---|---|---|
| bottom 环一圈 `T_ring_loop` | H 0–11：80 cycle；V12/13：106；V14–25：102；V26/27：108 | 各 `Network_parameter<N>.csv` |
| top 环一圈 `T_ring_loop` | ring0/1：42 cycle（闭合边 latency 2） | `parameter_AI_top/ring_cfg/Network_parameter0/1.csv` |
| 1 cycle 时间 | bottom 0.556 ns（1.8 GHz）；top 0.4 ns（2.5 GHz） | `noc_clk_frequency` |
| bottom H 环 dat/req 每跳 | 2–4 / 1–4 cycle | §9.2 |
| bottom V 环 dat/req 每跳 | 1–10 / 1–8 cycle（V12/13、V26/27 为 1–7 / 1–6） | §9.2 |
| top 每跳 dat/req | 1–3 / 1–3 cycle | §9.2 |
| NI in/out 固定抖动 | 3DIO 2/2、HA 2/(1,2,1,2)、SLLC 1/1、RBRG 0/4、AIC 0/1、COC 0/1 | §9.5 |
| 环平面吞吐 | bottom 1.8 G flit/s/平面；top 2.5 G flit/s/平面；每环 6 平面 | §9.3 |
| D2D SLLC 名义字节率 | 769 × 1.8 / 8 ≈ **173.0 GB/s** / SLLC | `sllc_d2d_common.toml` |
| D2U SLLC 名义字节率 | 240 × 1.67 / 8 ≈ **50.1 GB/s** / SLLC | `sllc_d2u_common.toml` |
| HHA→DMC | 256 bit × 1.6 GHz / 8 ≈ **51.2 GB/s** / DMC（2 个 mbridge 通道） | `hha.conf`、`TopologyAndIDMap.cfg` |
| L2Buf bank 总线 | 512 bit × (1.8×3) GHz / 8 ≈ **345.6 GB/s** | `L2Buf.csv` |
| 3DIO 跨 die | 位宽未配置，只能给 2.5 GHz 与 48 链路/die | §14-20 |
| 名义总平面吞吐（bottom） | 28 环 × 6 平面 × 1.8 G = **302.4 G flit/s**（双向分开计） | §9.3 |
| 名义总平面吞吐（top） | 每 die 2 环 × 6 平面 × 2.5 G = 30 G flit/s；6 颗合计 180 G flit/s | §9.3 |
| RBRG 单向吞吐 | 每 CP 每端 6 平面 × 1 flit/cycle（`outLatency 4`） | §9.4 |
| credit / 缓冲 | 见 §9.5/§9.6；`fc_config` 默认关，cbusy 只标记 | §10.6 |

## 10. 机制详解（i-tag / e-tag / cbusy / RBRG SWAP）

> 本章全部以源码为准，路径在原仓库根下。每个机制给出：状态变量 → 触发条件 → 动作 → 时序边界 → 外部可实现伪代码 → 本导出配置值 → 边界/待确认。
> 概念：一个 CS 有 **CC** 和 **CW** 两个 Highway 方向（索引 0/1）；每个 NI 有两个槽位 `UP/DOWN`（本导出全部在 `UP`）；每 NI 有 CC/CW 两个“buffer 方向”（Split Buffer 侧）。

### 10.1 共同的数据结构与状态

| 对象 | 字段 | 含义 |
|---|---|---|
| `NetworkFlit` | `valid` | false = 标签占位（无实际载荷），仍可沿 ring 前进 |
| | `sender_tagged` / `tagger_sender_ID{StationID,PortID}` / `sender_tagger_OutputPort` | i-tag：哪个 CS 的哪个 NI 打了 tag，以及 tag 的目标方向 |
| | `dest_port_tagged` / `tagger_dest_ID.StationID` | e-tag：目标 NI 方向是否已被某个 CS 打 tag |
| | `sent_tag` / `m_canCancel` | 本地等待 flit 是否已用过 i-tag；tag flit 是否“可取消”（第 2 次触碰才真正取消） |
| | `checked_time` | 本地等待 flit 最近一次被检查的时间（i-tag 阈值用） |
| | `flit_cbusy` / `flit_cbusy_src` | 拥塞标记 0..3，来源 `CBUSY_SRC_NOC_RB` 等 |
| | `m_nocRouterInfo.m_secSwapFlag` / `m_onceSecSwapFlag` | L2 swap：本环加主环目标 / 已进入主环绕行 |
| `TNetworkInterfaceBase` | `m_l1SwapState / m_l1SwapCurrDirection / m_l1SwapDirectionRR / m_l1SwapInputCurNum / m_l1SwapInputAllNum / m_l1SwapStateByIngress` | L1 swap（§6.5） |
| | `m_l2SwapState / m_l2SwapCycleRemain / m_outputStallCycle` | L2 swap（§6.5） |
| | `m_ejectCbusy`、`m_outputFailWinCount`、`m_outputFailCurCount` | cbusy（§6.6） |
| | `m_pOutputReserve`（`TReserveState*`） | 输出侧 e-tag 状态 |
| `TCsHighWay` | `m_sendFlit[dir]` | 本 CS 本周期要注入 highway 的 flit（可能被 tag 成占位） |
| | `m_haveItag` | 本 CS 是否已对某方向用过 i-tag（每 CS 全局一个） |
| | `m_outputFailCntList[ni][dir]` | 弹出失败计数 |
| `TReserveState` | `m_maxReserveSlots`、`m_reservedSlots`、`m_tagNum`、`m_inputsTag[]`、`m_inputSlotsReserved[]`、`m_tagTime[]`、`m_preGrantInput`、`m_inputPortPreviouseTaggedFlitDrop` | e-tag slot 预留（§6.4） |
| `TRingConfig` | `m_oneCycleLatency`、`m_etagReserveCycle`、`m_topology` | 每环延迟基准、e-tag 窗口、是否为 HalfRing |
| `TMultiRing` | `m_swapMainRingList`（来自 `swapMainRing`）、`m_sllcSpecialSecSwapGroup`、`m_ringDist` | L2 swap 主环与特殊组 |

【代码】`esl/MODEL/Ring/include/chi_ring_common.h`（`NetworkFlit`）、`TCsHighWay.h`、`TNetworkInterfaceBase.h`、`TReserveState.h`、`TRingConfig.h`。

### 10.2 NI 输入侧的候选仲裁优先级（`candidateArb`）

两个 Input Head（CC、CW）都非空时，按顺序：

1. **只有一侧有 flit** → 选那一侧（`m_inputHighwayRedirectEn` 时可能改走另一方向 highway）。
2. **i-tag 优先**：`isHighwayItag(dir, ni)` 为真的方向优先（可把 buffer 方向与 highway 方向分离）。
3. **L1 swap 状态**：`highway_dir = m_l1SwapCurrDirection`，`buffer_dir = m_l1SwapDirectionRR`；不按 flit 的 `outport_id`。
4. **highway 空**的一侧优先。
5. **输入 buffer 更满**的一侧优先（含 `busyDirectionEn/busyDirection/busyDirectionTh`）。
6. **最后方向 RR**：选上一次反方向（`m_lastInputDir`）。

【代码】`TNetworkInterfaceBase::candidateArb()`。

### 10.3 i-tag（注入侧：占位 + 替换）

#### 10.3.1 目的

某个本地 NI 的 flit 想在本 CS 注入 highway，但目标方向的 `m_sendFlit[dir]` 已被前一个 flit 占用（同一周期每 CS 每方向只能注入 1 个）。若一直排队，本地 flit 可能被“源源不断的直通流量”饿死。i-tag 允许本地 flit **先把正在经过的一个 highway flit 标成“自己的占位”**，等本地 flit 到达队头时把占位替换成真实 flit，从而在流水线上获得自己的 slot 而不丢数据。

#### 10.3.2 触发条件（`TCsHighWay::sendFlitToWay()` 的 else 分支）

全部满足才打 tag：

```text
m_sendFlit[dir] != nullptr                              // 方向已被占用
&& !localFlit->sent_tag                                 // 本本地 flit 还没用过 i-tag
&& !m_haveItag                                          // 本 CS 还没对任何方向用过 i-tag
&& (localFlit->checked_time + 2 * itagThreshold <= now) // 已等待至少 2×阈值
&& m_sendFlit[dir]->valid                               // highway 上是真实 flit（不是空/占位）
&& !isSlotReservedFlit(m_sendFlit[dir])                 // 不是 e-tag 预留 slot 的 flit
```

触发后：

```text
CurFlit = m_sendFlit[dir];
CurFlit->sender_tagged         = true;
CurFlit->tagger_sender_ID      = {StationID: 本 CS, PortID: 本 NI(inport)};
CurFlit->sender_tagger_OutputPort = dir;
CurFlit->m_canCancel           = false;   // 第一次不可取消
localFlit->sent_tag            = true;
m_haveItag                     = true;
```

#### 10.3.3 替换/取消（`TCsHighWay::tryItagProcess(dir)`）

每个周期对两个方向，若 `m_sendFlit[dir]` 是空 flit 且 `sender_tagged && tagger_sender_ID.StationID == 本 CS && sender_tagger_OutputPort == dir`：

```text
input   = tagger_sender_ID.PortID;           // 打 tag 的那个 NI
cand    = NI(input)->peekCandidate(dir);     // 本地等待 flit 是否已到队头、且方向匹配
if cand 存在 && 同方向 && NI 可注入:
    copyTagStatusToOther(CurFlit, cand);     // 继承 tag/slot 状态
    if !CurFlit->m_canCancel:  cand->m_canCancel = true;   // 第一次：保留可取消标记
    else:                      cand->sender_tagged = false; m_haveItag = false; // 第二次：真取消
    delete CurFlit;                          // 释放占位
    CurFlit = cand;                          // 新 flit 接管 highway slot
    NI(input)->popCandidate(dir);
else:
    // 本地 flit 没赶上：第一次先置 m_canCancel=true；第二次才真正撤销 tag
    if CurFlit->m_canCancel: CurFlit->sender_tagged = false; m_haveItag = false;
    else:                    CurFlit->m_canCancel = true;
```

要点：
- `m_canCancel` 是“**两拍确认**”：tag 后第一拍发现本地 flit 未就绪，不立即撤销（给流水线一拍机会）；第二拍仍未就绪才撤销。替换成功也会把 `m_canCancel` 传给新 flit。
- 占位 flit `valid=false`：它会继续沿 ring 走，但不会携带有效载荷；若它被输出到 NI（占位到达目标 CS 而未被替换），只可能发生在 tag 后取消前的窗口。
- 若该 NI 在 flow-control 下且 token 不足，且不在 L1/L2 swap 且未进入 steady，`tryItagProcess` 直接返回（不替换）。

#### 10.3.4 与 e-tag 的关系

- i-tag 在 **注入侧（本地 NI → highway）**；e-tag 在 **弹出侧（highway → 本地 NI）**。
- 二者共用“占位”概念，但状态互斥检查：i-tag 不会标记 `isSlotReservedFlit()` 的 flit（e-tag slot 预留的 flit）；e-tag 只对 `dest_port_tagged=false` 的 flit 打 tag。
- 实现建议：把两者做成独立状态机，但都通过 `NetworkFlit` 上的标记传播，避免在 NI 内部复制 flit 时丢失（`copyTagStatusToOther` 需复制 `sender_tagged / dest_port_tagged / m_canCancel / flit_cbusy` 等）。

#### 10.3.5 本导出配置

- `itagThreshold = 64`：`port_3dio.toml`、`port_3dio_prob_reject.toml`、`port_ha.toml`、`port_sllc_d2d.toml`、`port_sllc_d2u.toml`、`port_aic.toml`、`port_coc.toml` 全部是 64；**RBRG（`port_ChangeRing_cc/cw.toml`）没有配置该项** → 用 `TPortConfig` 默认值 **100**（trigger 条件为 `2×100=200` 周期，见 §10.8）。
- 公式：等待 ≥ `2 × 64 = 128` 个 NoC 周期才允许打 i-tag。

#### 10.3.6 外部实现伪代码

```python
def send_flit_to_way(cs, ni, flit, direction, now):
    if cs.send_flit[direction] is None:
        cs.send_flit[direction] = flit; ni.pop_candidate(direction); return True
    cur = cs.send_flit[direction]
    # L1 swap 下允许“输出后直接替换空占位”
    if ni.l1_swap_state and cur.valid is False:
        flit.copy_tag_status_from(cur); cs.send_flit[direction] = flit; ni.pop_candidate(direction); return True
    if (not flit.sent_tag) and (not cs.have_itag) \
       and flit.checked_time + 2 * ni.cfg.itag_threshold <= now \
       and cur.valid and not cur.is_slot_reserved:
        cur.sender_tagged = True
        cur.tagger_sender = (cs.id, ni.slot); cur.tagger_out_dir = direction
        cur.can_cancel = False
        flit.sent_tag = True; cs.have_itag = True
    return False

def try_itag_process(cs, direction, now):
    cur = cs.send_flit[direction]
    if cur is None or cur.valid: return
    if not (cur.sender_tagged and cur.tagger_sender.cs == cs.id and cur.tagger_out_dir == direction): return
    ni = cs.ni(cur.tagger_sender.slot)
    if ni.fc_active and ni.token(0) < 1 and not (ni.l1_swap_state or ni.l2_swap_state) and not ni.fc_steady:
        return
    cand = ni.peek_candidate(direction)
    if cand and same_dir(cand.outport_id, direction) and ni.is_into_way():
        cand.copy_tag_status_from(cur)
        cand.can_cancel = True if not cur.can_cancel else cand.can_cancel
        if cur.can_cancel: cand.sender_tagged = False; cs.have_itag = False
        cs.send_flit[direction] = cand; ni.pop_candidate(direction)
    else:
        if cur.can_cancel: cur.sender_tagged = False; cs.have_itag = False
        else:              cur.can_cancel = True
```

### 10.4 e-tag（弹出侧：输出 slot 预留）

#### 10.4.1 目的

flit 在 highway 上走到目标 CS，要弹出到本地 NI；若目标 NI 的输出缓冲/credit 暂时不够，该 flit 会被留在 highway 上再多绕一圈（甚至多次）。e-tag 让该 CS **记住“我正等这个 NI 的 slot”**，并在 NI 空出一个 slot 时（`grantReserveSlot`）把某个 tag 的输入方向“预留”下来，使从该 CS 来的后续 flit 能在窗口内优先获得该 slot。

#### 10.4.2 状态（`TReserveState`，每个 NI 输出侧一个）

| 字段 | 初值 | 含义 |
|---|---|---|
| `m_maxReserveSlots` | 1（`setMaxReserveSlots(1)`） | 每 NI 最多预留 1 个 slot |
| `m_reservedSlots` | 0 | 当前已预留 slot 数（≤ max 且 ≤ m_tagNum） |
| `m_tagNum` | 0 | 当前 tag 数 |
| `m_inputsTag[dir]` | false | dir∈{CC,CW}：该 buffer 方向是否已有 tag |
| `m_inputSlotsReserved[dir]` | false | 该方向是否已拿到预留 slot |
| `m_tagTime[dir]` | 0 | tag 时间 |
| `m_preGrantInput` | 0 | 预留 RR 指针 |
| `m_inputPortPreviouseTaggedFlitDrop` | 0 | HalfRing 下“前一次 tag 的输入口”，用于 `tryToTag` 的单口限制 |
| `m_isHalfRing` | `topology == HalfRing` | 本导出全 FullRing → false |

#### 10.4.3 打 tag（`TCsHighWay::canSendFlitToLocal()`）

```text
if !tgtNI->canOutput(dir):                  // 输出私有缓冲满 或 outCrd <= reservedSlots
    if !flit->dest_port_tagged:
        flit->dest_port_tagged = reserve->tryToTag(dir, now)
        flit->tagger_dest_ID.StationID = 本 CS
    return false
if flit->dest_port_tagged && flit->tagger_dest_ID.StationID == 本 CS:
    if reserve->checkSlotReserved(dir, now): reserve->clearReserveBit(dir)
return true                                  // 允许弹出
```

`tryToTag(dir, now)`：

```text
if m_isHalfRing:
    if m_inputPortPreviouseTaggedFlitDrop != dir: return false   // 只有“单输入口”可 tag
    dir = 0
if m_inputsTag[dir]: return false          // 已有 tag：失败（注意：超时清理不在这里）
m_tagNum++; m_inputsTag[dir] = true; m_tagTime[dir] = now; return true
```

`canOutput(dir)` 的精确含义（`TNetworkInterfaceBase.cpp:653-655`）：

```text
return !m_outputPrivateBuf[dir].full() && m_outBufCrdNum >= m_reservedSlots;
```

#### 10.4.4 预留 slot（`grantReserveSlot()`）

NI 每成功弹出一个输出 flit（`popFlitFromOut()`）时，若 **不在 L1 swap 状态** 则调用一次：

```text
if m_reservedSlots < m_tagNum && m_reservedSlots < m_maxReserveSlots:
    for i in RR from m_preGrantInput:
        reservCycle = m_tagTime[i] + oneCycleLatency - now
        if m_inputsTag[i] && !m_inputSlotsReserved[i] && reservCycle <= m_etagReserveCycle:
            m_inputSlotsReserved[i] = true; m_reservedSlots++; m_preGrantInput = i; return true
return false
```

要点：
- **只有“还在路上”的 tag 才会被授予**：`tagTime + oneCycleLatency - now <= etagReserveCycle`。若 flit 已经过了目标 CS 但仍未弹出（多绕圈），`tagTime` 落后不多时可能仍满足；绕得越久越可能失败。
- **预留是方向级、不是 flit 级**：同方向后续任何 flit 的 `dest_port_tagged`（只要 `tagger_dest_ID` 是本 CS）都会在 `checkSlotReserved` 时命中并 `clearReserveBit`；而没被打 tag 的 flit 同样可正常弹出（`canOutput` 只看缓冲和 credit）。
- `checkSlotReserved(dir, now)` 会刷新 `m_tagTime[dir]=now`，因此“命中后未真正弹出但成功检查”的 tag 会续期。
- **L1 swap 期间不授予**（`popFlitFromOut` 里的条件）；退出 L1 后恢复。

#### 10.4.5 清理

- 命中清理：`canSendFlitToLocal` 在 `dest_port_tagged` 属于本 CS 且 `checkSlotReserved` 为真时 `clearReserveBit`。
- 超时清理（`TNetworkInterfaceBase::tryClearEtag()`，由 NI 每周期调用）：
  ```text
  timeout = oneCycleLatency + 3
  if m_tagTime[i] + timeout < now: clearReserveBit(i)
  ```
- `clearReserveBit`：`m_tagNum--`、清 `inputsTag`/`inputSlotsReserved`（若预留则 `m_reservedSlots--`）、记录 `m_inputPortPreviouseTaggedFlitDrop`。

#### 10.4.6 与本导出配置相关的数值

- `m_maxReserveSlots = 1`（每个 NI 最多 1 个预留 slot）。
- `m_oneCycleLatency`：`TRingConfig::computeOneCycleLatency()` 把每条 `Link` 的 latency 加到**左端口**（`cs.at(LEFT_PORT) += latency`，`cs.at(RIGHT_PORT) += 1`），即“环上最坏情况（coast）”的统计；具体端到端路径延迟见 §9.2 的逐跳表。
- `m_etagReserveCycle`：
  - **AI_TOP_DIE** = 10（`parameter_AI_top/ring_cfg/Network_parameter_common.csv`）。
  - **AI_BOTTOM_DIE**：配置文件里**没有**该字段 → 使用构造函数初值（`TRingConfig` 未在 `reset()` 中赋值，实现时建议按 0 处理：非零窗口的预留会很快过期，较弱；见 §14-16）。
- 超时窗口 = `oneCycleLatency + 3` 个 NoC 周期。

#### 10.4.7 外部实现伪代码

```python
def can_send_flit_to_local(cs, flit, tgt_ni, direction, now):
    if not is_local_port(flit.outport_id): return False
    if not tgt_ni.can_output(direction):
        if not flit.dest_port_tagged:
            flit.dest_port_tagged = tgt_ni.reserve.try_to_tag(direction, now)
            flit.tagger_dest_cs = cs.id
        return False
    if flit.dest_port_tagged and flit.tagger_dest_cs == cs.id:
        if tgt_ni.reserve.check_slot_reserved(direction, now):
            tgt_ni.reserve.clear(direction)
    return True

def on_pop_from_out(ni, now):
    if not ni.l1_swap_state: ni.reserve.grant(now)

def try_clear_etag(ni, now):
    for d in (0, 1):
        r = ni.reserve
        if r.inputs_tag[d] and r.tag_time[d] + ni.one_cycle_latency + 3 < now:
            r.clear(d)
```

### 10.5 RBRG SWAP（L1 / L2）

#### 10.5.1 名词对齐

- **RBRG** = `TNetworkInterfaceRbrg`：`ConnectPoint` 两端成对创建的跨环 NI。它们之间无 `TBridge`，一个 flit 从一个 RBRG 的输入直接到对侧 RBRG 的输出；出来后在新环上重新计算方向/目标 CS（`reInitializeNetworkFlit()`）。
- **L1 swap**：NI 级（每个 NI 独立）的 cc/cw 转向，由输出缓冲余量触发；RBRG 的 cc 侧和 cw 侧初始方向不同（dat 段 `l1SwapDirection=0/1`），所以同一 CP 两边在 L1 下会“一上一下”。
- **L2 swap**：NI 进入持续 42 周期的“主环绕行”状态；在此期间，CS 把要注入的 flit 标 `m_secSwapFlag`，目标改为主环上的 CP 位置，绕开当前环的拥塞。

#### 10.5.2 L1 swap 状态机（`TNetworkInterfaceBase::updateSwapState()`）

```text
enter_c1 = l1SwapEnterByIngress && hasNoInputInLast(l1SwapIngressTh * 8)
enter_c2 = l1SwapEnterByOutBuffer && (getOutSlotWithCrd() < l1SwapOutBufferThLow)
exit_c1  = (!l1SwapExitByIngress || !m_l1SwapStateByIngress) || (m_l1SwapInputCurNum >= l1SwapIngressTh)
exit_c2  = getOutSlotWithCrd() > l1SwapOutBufferThHigh
exit_c3  = true

if !state and (enter_c1 || enter_c2): state = true; state_by_ingress = enter_c1; l1SwapInputCurNum = 0
if  state and exit_c2 && (exit_c1 || exit_c3): state = false
```

在 L1 状态下的行为：

1. **候选仲裁**（§10.2 优先级 3）：`highway_dir = m_l1SwapCurrDirection`，`buffer_dir = m_l1SwapDirectionRR`；此时 flit 的 `outport_id` 可能与本周期 highway 方向不一致（= 转向）。
2. **方向 RR**：每次从本地 NI 成功注入一个 flit 到 highway，`m_l1SwapInputAllNum++`；当 `m_l1SwapInputAllNum % 2 == 0` 时翻转 `m_l1SwapDirectionRR`（每 2 个 flit 换一次 buffer 方向）；`m_l1SwapInputCurNum++` 用于 `exit_c1`。
3. **出口侧**（`TCsHighWay::tryWayToLocal`）：
   ```text
   if tgtNI.l1SwapState:
       if highway_direction != NI.m_l1SwapCurrDirection: block("direction mismatch")
       if !peekCandidate(highway_direction):             block("no input flit")
   else if tgtNI.getOutSlotWithCrd() < l1SwapOutBufferThLow:
       block("insufficient output buffer")
   ```
   即 L2 允许的“先出后进”在这里变为“同拍必须既有可出 flit、又有可进 flit”（`insertAfterRemoval=true` 从根上消除“只下不上”）。
4. **NI 输入侧（split buffer）方向选择**：`pushFlitToIn` 中若 `m_splitCrdNum[dir]==0 && m_l1SwapState`，会改用 swap 方向（`swap_change_dir`），使本地到达的 flit 进入 swap 目标方向的 split buffer。
5. **L1 期间不授予 e-tag slot**（§10.4.4）。

#### 10.5.3 L1 在本导出里的具体配置

| 字段 | 3DIO | HA | D2D/D2U SLLC | RBRG cc | RBRG cw | AIC/COC |
|---|---|---|---|---|---|---|
| `l1SwapEn` | 未显式（默认 false） | 未显式（默认 false） | **true** | **true** | **true** | 未显式（默认 false） |
| `l1SwapDirection` | — | — | **2** | dat: **0** | dat: **1** | — |
| `l1SwapEnterByIngress` | — | — | false | 未配置（默认 false） | 同左 | — |
| `l1SwapEnterByOutBuffer` | — | — | true | **true**（配置为 `true`，ThLow=3） | 同左 | — |
| `l1SwapOutBufferThLow/High` | — | — | 3 / 5 | **3 / 5** | 同左 | — |
| `l1SwapIngressTh` | — | — | 32 | 32 | 同左 | — |
| `maxSplitNum` (dat) | 1 | 1 | 1（dat）/2（其它） | **1** | **1** | AIC 1（dat）/COC 1 |
| `insertAfterRemoval` | true | true | true | **true** | true | true |

> `l1SwapDirection=2` 表示“双向自动”（`HIGHWAY_DIRECTION_NUM`），配合 `maxSplitNum=2`；dat 段 `maxSplitNum=1`，所以 RBRG dat 用固定方向 0/1，req/rsp/snp 用 2（见 §10.5.6 的约束）。

实现时按 `TPortConfig` 的规则：channel section 未写的字段用 `[common]`，`[common]` 未写的用默认值；`TPortConfig::validateConfig()` 对 `l1SwapEn=true` 时检查“`maxSplitNum==2` ↔ `l1SwapDirection==2`、`maxSplitNum<2` ↔ `l1SwapDirection∈{0,1}`”，并要求 `insertAfterRemoval=true`。

#### 10.5.4 L2 swap 状态机与“主环绕行”

状态机（同 `updateSwapState()`）：

```text
enter_c1 = l2SwapEnterByIngress && hasNoInputInLast(l2SwapInOutTh * 8)
enter_c2 = l2SwapEnterByEgress  && m_outputStallCycle >= l2SwapInOutTh * 8
if !state and (enter_c1 || enter_c2):
    state = true; m_l2SwapCycleRemain = l2SwapDuration
if state:
    m_l2SwapCycleRemain--; if remain == 0: state = false
```

每个 CS 每周期 `TCsHighWay::mark_lvl2_swap()`：若该 CS 的任一本地 NI 在 L2 swap：

```text
for direction in (CC, CW):
    f = m_sendFlit[direction]
    if f is valid and !f.m_nocRouterInfo.m_secSwapFlag:
        f.m_nocRouterInfo.m_secSwapFlag = true
        tgtPort = f.m_nocRouterInfo.m_localDiePortId
        dist    = getDistOfRingToTgtPort(channel, thisRing, tgtPort)
        if tgtPort ∈ m_sllcSpecialSecSwapGroup:
            getGoSwapMainRingCs(...) → newCs/newPort;   f.m_tgtCs |= newCs; f.m_tgtport |= newPort
        elif (isSwapMainRing && dist > 2) || (!isSwapMainRing && dist > 1):
            getGoSwapMainRingCs(...) → newCs/newPort;   f.m_tgtCs |= newCs; f.m_tgtport |= newPort
```

`getGoSwapMainRingCs(channel, srcRing, srcCs, ...)`：在 `swapMainRing` 列表里找与 `srcRing` 的 ring 距离正好 = 2 的主环（即“中间隔一个环”的那条主环），把 `srcRing` 上通往该主环的所有 CP 位置（CS/port）加入目标集合；`direction` 取其中最短 latency 的那条。

`m_secSwapFlag` 离开本环时被转成 `m_onceSecSwapFlag`（`TNetworkInterface::pushFlitToOutBuffer()` / `TNetworkInterfaceRbrg::reInitializeNetworkFlit()`），下一环：
- RBRG：若 `m_secSwapFlag || m_onceSecSwapFlag` → `getThisRingTgt(nextRing, nextCs, tgtPort, ...)` 重算**本环**的目标 CS/port 和方向；之后 `m_onceSecSwapFlag` 保持 true，继续做重算。
- 普通 NI：`adaptRouteFlag || m_onceSecSwapFlag` 时同样 `getThisRingTgt()`。
- 一旦离开主环路线到目标环，`m_onceSecSwapFlag` 依旧保持（表示“绕行过一次”），但目标就是真实目标端口。

**本导出参数**：
- `swapMainRing 0 1 12 13`（bottom）：主环 = H0/H1 + V12/V13。
- `l2SwapInOutTh = 64`，`l2SwapDuration = 42`，`l2SwapEnterByIngress=false`、`l2SwapEnterByEgress` 未显式（`TPortConfig` 默认 false）→ **本导出 L2 swap 默认不会进入**，直到有人把这两个开关打开。`port_ChangeRing_cc/cw.toml` 写的是 `l2SwapEn=true`、`l2SwapInOutTh=64`、`l2SwapDuration=42`；`port_sllc_d2d/d2u.toml` 同样是 `l2SwapEn=true`、`l2SwapInOutTh=64`、`l2SwapDuration=42`，也没有显式 enter 开关。（⚠️ 若需要 L2 生效，必须同时打开 enter 条件；见 §10.5 与 §14-18。）
- `sllcSpecialSecSwap`：本导出 `manyring.csv` **没有**该配置行 → `m_sllcSpecialSecSwapGroup` 为空。

#### 10.5.5 RBRG 侧与“L1 一上一下”的实现要点

- CP 两个端点（cc 侧 / cw 侧）在 `dat` 方向的 `l1SwapDirection` 分别是 0/1；`initBufList()` 把 `m_l1SwapCurrDirection` 初始化为该值，所以进入 L1 后两边方向固定相反。
- L1 下，`tryWayToLocal` 要求同拍能弹出且能注入；`candidateArb` 用 swap 方向而不是 `outport_id` → 实现时必须**允许 flit 在 CS 内改方向**（原路由的 outport 与 swap 方向不一致时，由 swap 状态决定本周期的实际注入方向）。
- L1 结束后方向回到按 `outport_id` 正常路由。
- `isHighwayEmpty()` / `isHighwayItag()` 在 `candidateArb` 中用于判定“highway 是否空/是否有本 NI 的 i-tag”，实现时需与 i-tag 状态一致。

#### 10.5.6 外部实现伪代码

```python
def update_swap(ni, now):
    pc = ni.cfg
    if pc.l1_swap_en:
        enter_c1 = pc.l1_enter_by_ingress and ni.no_input_in_last(pc.l1_ingress_th * 8)
        enter_c2 = pc.l1_enter_by_outbuf   and ni.out_slots_with_crd() < pc.l1_th_low
        exit_c1  = (not pc.l1_exit_by_ingress or not ni.l1_by_ingress) or ni.l1_input_cur >= pc.l1_ingress_th
        exit_c2  = ni.out_slots_with_crd() > pc.l1_th_high
        if not ni.l1_state and (enter_c1 or enter_c2):
            ni.l1_state, ni.l1_by_ingress, ni.l1_input_cur = True, enter_c1, 0
        elif ni.l1_state and exit_c2 and (exit_c1 or True):
            ni.l1_state = False
    if pc.l2_swap_en:
        e1 = pc.l2_enter_by_ingress and ni.no_input_in_last(pc.l2_th * 8)
        e2 = pc.l2_enter_by_egress  and ni.output_stall_cycle >= pc.l2_th * 8
        if not ni.l2_state and (e1 or e2):
            ni.l2_state, ni.l2_remain = True, pc.l2_duration
        elif ni.l2_state:
            ni.l2_remain -= 1
            if ni.l2_remain == 0: ni.l2_state = False

def mark_l2(cs):
    if not any(ni.l2_state for ni in cs.local_nis): return
    for d in (CC, CW):
        f = cs.send_flit[d]
        if f and f.valid and not f.router.sec_swap:
            f.router.sec_swap = True
            dist = ring.dist_to_port(f.local_port)
            if f.local_port in multiring.sllc_special_sec_swap:
                add_main_ring_targets(cs, f)
            elif (ring.is_swap_main and dist > 2) or (not ring.is_swap_main and dist > 1):
                add_main_ring_targets(cs, f)

def add_main_ring_targets(cs, f):
    for mr in multiring.swap_main_rings:
        if multiring.ring_dist[cs.ring][mr] != 2: continue
        for cp in multiring.cps_between(cs.ring, mr):
            f.tgt_cs |= bit(cp.cs); f.tgt_port |= bit(cp.cs) if cp.port == DOWN else 0
            f.direction = min(f.direction, cs.dir_to(cp.cs))
```

### 10.6 cbusy（拥塞标记与默认流控）

#### 10.6.1 两种来源

1. **eject cbusy（NI 输出/弹出失败）**：`TCsHighWay` 每完成一个统计窗口，把本 NI 的 UP+CW/CC 输出失败数加起来，与 `ejectCbusyThHeavy/Middle/Light` 比较，得到 `m_ejectCbusy ∈ {3,2,1,0}`：
   ```text
   totalFail = Σ_dir  m_outputFailWinCount[ni][dir].back()
   if totalFail >= ThHeavy : 3
   elif totalFail >= ThMiddle: 2
   elif totalFail >= ThLight : 1
   else: 0
   ```
   窗口来自 `TRingConfig` 的 `m_inout_stat_win_size × m_inout_stat_win_num`（本导出 64×2 = 128 周期）。失败原因包括输出缓冲满、L1/L2 交换被阻塞、`probReject`（3DIO 对 AIC 目标的概率拒绝）等。
2. **buf cbusy（输出缓冲占用率）**：`popFlitFromOut`（普通 NI 与 RBRG）在 `bufCbusyEn=true` 时按占用率映射：
   ```text
   pct = output_buf_used / output_buf_depth          // RSP 还要取 DAT 通道占用率的最大值
   pct > 0.9 → 3 ; > 0.8 → 2 ; > 0.5 → 1 ; else 0
   ```

#### 10.6.2 写入 flit 的规则（本导出）

- **eject 方向**（`TCsHighWay::tryWayToLocal` 成功弹出前）：
  - `ejectCbusyDatToDatEject=true` → 把 `m_ejectCbusy` 写入 **DAT** flit 的 `flit_cbusy`；
  - `ejectCbusyRspToRspEject=true` → 写入 **RSP** flit；
  - 写入用 `max(existing, new)`，并置 `flit_cbusy_src = CBUSY_SRC_NOC_RB`。
- **注入方向**（`tryLocalToWay`）：按配置把上游通道的 cbusy 带过来（本导出全为 false）：
  - `ejectCbusyReqToRspInject`：RSP 注入时取 REQ/SNP 的 max；
  - `ejectCbusyDatToRspInject`：RSP 注入时取 DAT 的 max；
  - `ejectCbusyReqToDatInject`：DAT 注入时取 REQ/SNP 的 max。
- **buf cbusy**：DAT/RSP 的 `flit_cbusy` 取 `max(existing, 占用率等级)`（`CBUSY_SRC_NOC_RB`）。
- 全局 `global_flow_control_ring_en` 打开时，会调用 `FlowControlUnit::writeNocStatus(ring, now, nocClkPeriod, m_ejectCbusy)` 上报。

#### 10.6.3 本导出配置

| 位置 | ejectCbusyEn | 阈值 Heavy/Middle/Light | bufCbusyEn | Thd1/2/3 | 备注 |
|---|---|---|---|---|---|
| `port_3dio.toml` | **false** | — | **false** | 0.5/0.8/0.9 | 3DIO 端口 |
| `port_3dio_prob_reject.toml` | false | — | false | 0.5/0.8/0.9 | 同上 + AIC 目标概率拒绝 |
| `port_ha.toml` | false（默认） | — | false（默认） | 默认 | HA |
| `port_sllc_d2d.toml` / `_d2u.toml` | false（默认） | — | false（默认） | 默认 | SLLC |
| `port_ChangeRing_cc/cw.toml` | **true** | **16 / 8 / 8** | **false** | 0.5/0.8/0.9 | 只有 RBRG 开 eject cbusy |
| `port_aic.toml` | false | — | — | — | AIC |
| `port_coc.toml` | 未配置（默认 false） | — | — | — | COC |

- `TPortConfig` 默认值：`ejectCbusyThHeavy=32/ Middle=14/ Light=7`、`bufCbusyEn=false`、`Thd1/2/3=1/1/1`。
- `fc_config.csv`：`FlowCtrlEn false`、`ChannelEn false false false true`（DAT 通道使能）、`EMaxCredit 1`、`InMaxCredit 4`、`EjectCtrlEn/InjectCtrlEn false`、`LongDelayThresh 4`、`CsFailedEjectCntWindows 64`、`CsFailedInjectCntWindows 128`。
- `Network_parameter_common.csv`（top）：`flowCtrlEgr/IngCreditRate*Water 36`、`flowCtrlPunishMulL1/2/3 112/96/64`、`flowCtrlPunishSubL1/2/3 -2/-4/-8`、`flowCtrlRewardAdd*`；bottom 未配置这些表。
- 因此：**默认配置下 cbusy 只“标记”不“限流”**（标记仍写入 DAT/RSP flit；基于 cbusy 的 Eject/Inject 反压与全局流控都关闭）。

#### 10.6.4 外部实现伪代码

```python
def update_eject_cbusy(cs, ni, now):
    if not ni.cfg.eject_cbusy_en: ni.eject_cbusy = 0; return
    if now % ni.stat_window == 0:
        total = sum(ni.output_fail_win[d].last() for d in (0, 1))
        ni.eject_cbusy = 3 if total >= ni.cfg.th_heavy else \
                         2 if total >= ni.cfg.th_middle else \
                         1 if total >= ni.cfg.th_light else 0

def mark_cbusy(flit, level, ch):
    if ch == DAT and flit.dat: flit.dat.cbusy = max(flit.dat.cbusy, level); flit.dat.cbusy_src = 'NOC_RB'
    if ch == RSP and flit.rsp: flit.rsp.cbusy = max(flit.rsp.cbusy, level); flit.rsp.cbusy_src = 'NOC_RB'
```

### 10.7 与流控（fc_config / fc_flit）的关系

- 基于 `fc_config.csv` 的 Eject/Inject 反压走 `TNetwork::m_fcNet`：`fc_flit` 与 Highway **反向**逐周期移动，`getFcSlot()` 在本地 CS 写入 inFail 状态，远端 CS 读 `m_inFailLevelNet` 决定 `getInLevel()`；本导出 `FlowCtrlEn=false`，该路径不生效。
- cbusy 是**逐 flit 的标记**，不依赖 fc 网；两者可以并存（实现时先用 cbusy 标记，再在需要时接 fc 限流）。
- `global_flow_control_ring_en` / `global_flow_control_en` 的开关位置在 SoC 配置（实现时按 `m_pSocCfg` 读取；本导出未打开）。
- `U-turn` / `Push` / `leaf-tag` / `reservedChangeRingSlot` 都存在对应代码路径，但本导出配置未启用相应开关（`reservedChangeRingSlot false`、`m_dyn_leaf_tag_en=false`）。

### 10.8 本导出“机制开关总表”

| 机制 | 本导出状态 | 实现在哪里被打开 |
|---|---|---|
| i-tag | 所有设备 NI 的 `itagThreshold=64`（RBRG 用默认值）→ **可触发** | `TPortConfig`/`TCsHighWay` |
| e-tag | `m_maxReserveSlots=1`；top `etagReserveCycle=10`、bottom 未配置（按 0）→ **可触发但 bottom 窗口很紧** | `TReserveState`/`TNetworkInterfaceBase` |
| L1 swap | SLLC/RBRG 开；RBRG dat 方向固定 0/1，req/rsp/snp 双向 | `TPortConfig::m_l1Swap*` |
| L2 swap | `l2SwapEn` 在 SLLC/RBRG 为 true，但 enter 条件未打开 → **默认不进入** | `TPortConfig::m_l2Swap*`、`mark_lvl2_swap` |
| cbusy | RBRG eject cbusy 开（16/8/8），其它端口关；buf cbusy 全关 | `TPortConfig`/`TCsHighWay` |
| fc_config | 全关（`FlowCtrlEn false`） | `TRing::initializeFcCfg` |
| 全局流控 | 未打开 | `TRing` 构造（`m_pSocCfg->m_globalFlowCtlRingEnable`） |
| leaf-tag / Push / U-turn / slot 预留 | 未启用 / 默认 | `TRingConfig`/`TCsHighWay` |

## 11. 对接节点模块简述

| 节点模块 | 位置 | 与 NoC 的接口 | 关键参数/说明 |
|---|---|---|---|
| **AIC**（Davinci 核） | AI_TOP_DIE | 每核 2 个 CHI port；1x1 Bridge 接 ring0/1 | 10 核/top die，20 端口；`ai_core_port_list 0x0–0x13`；`port_cnt_per_aic 2`；`aic_clk 1.4/1.5 GHz` |
| **COC**（Coalesce Buffer） | AI_TOP_DIE | 每 COC 2 个 ring port（0x40+2i / 0x41+2i）+ 1 个 IO_PORT；1x1 Bridge | 8 COC/top die；`p_ring_port_cnt 2`、`p_io_port_cnt 1`、`p_cache_port_cnt 4`；负责 AI 核请求聚合/多播 |
| **3DIO** | bottom die H/V 环对 + top die COC IO | bottom：每个链路索引两个 1x2 Bridge（H、V 各一）；top：3Dio top 端口接 COC IO_PORT | 48 条/die；`p_frequency 2.5`、`p_resource_pool_size 2048`、`p_sub_channel_cnt 1,2,1,2`、`p_3dio_has_xbar false`、`p_max_credit2NOC 7` |
| **HA / HHA** | AI_BOTTOM_DIE | 1x2 Bridge 接相邻两条 V ring | 96 个 ring 端口；HHA 是 home node/目录/DMC 接口；`p_dirSetCntPerL2 512`、`p_l2CacheDirWayCnt 10`、`p_sectorNumPerCacheLine 4`、`p_l2_cnt_per_hha 3`、`p_pipelineCnt 2`、`p_pipelineDepth 5`、`p_dmcDatBusWidthInBit 256` |
| **L2Buf** | AI_BOTTOM_DIE（HHA 直连） | **不占 ring NI**；HHA 通过 direct-link 端口接 L2Buf | `bus_width 512`、`max_req_size 256`、`bank_cnt 8`、`bank_group_cnt 2`、`l2_pipe_depth 12`、`rx_dat_buf_capacity 512`；`direct_link_hha_l2 true`、`l2_bufferless_en true` |
| **HBM / DMC** | AI_BOTTOM_DIE | HHA 的 DMC 接口；不占 ring NI | `ddr_version hbm_v121`、`hbm_dmc_clk_frequency 1.6`；DMC 256-bit；`mbridge_channels 2` |
| **D2D_SLLC** | AI_BOTTOM_DIE | 1x1 Bridge 接 V ring；经 16 个 NIXbar 汇聚 | 32 个 ID/die；28 条实际链路；`sllc_d2d_xbar true`、`sllc_d2d_xbar_merge false`；`txPLD 769`、`sllc_phy_clk_GHz 1.8` |
| **D2U_SLLC** | AI_BOTTOM_DIE → IO_DIE | bottom：L0/L1 Xbar 接 V ring；IO：直接接 ring | 16 个 ring NI/die（0x20–0x2f）；外部链路 10 条/die；本导出 IO die 未实例化；`txPLD 240`、`sllc_phy_clk_GHz 1.67` |
| **STARS** | AI_BOTTOM_DIE | 1x2 Bridge 接 V12/V13 CS4 | 1 个/die，端口 0x280；`stars.conf frequency 1.0`；TaskScheduler `ts_port_id 0x488` |
| **UB（Unified Bus）** | IO_DIE（配置） | 1x2 Bridge 接 ring0/1 | 70 个 UB 端口；本导出 IO die 未实例化 |
| **CCUM / TATP / PCIE** | IO_DIE（配置） | 1x2 Bridge 接 ring0/1 | 各 3 个；本导出 IO die 未实例化 |
| **L3 / Taishan CPU** | AI_BOTTOM_DIE（配置） | 端口 0x290/0x291、0x294/0x295，但不在 `manyring.csv` | 本 NoC 拓扑未建模；见 §14-5 |

【配置】`parameter_AI_top/TopologyAndIDMap.cfg`、`coalesce_buffer.cfg`、`parameter_AI_bottom/hha.conf`、`L2Buf.csv`、`parameter_base/3Dio.cfg`、`sllc_d2d_common.toml`、`sllc_d2u_common.toml`、`stars.conf`、`parameter_IO/*`。

## 12. 文件与复算方法

### 12.1 权威文件

| 文件 | 用到的内容 |
|---|---|
| `parameter_AI_bottom/ring_cfg/manyring.csv` | `sub_channel_cnt/ring_cnt/Hring_cnt/routingStrategy*/swapMainRing/aic3dioAllTgtEn/portIdGroup/ConnectPoint/ConnectDev` |
| `parameter_AI_top/ring_cfg/manyring.csv` | 同上（top 无 SLLC，无 ConnectPoint） |
| `parameter_AI_*/ring_cfg/Network_parameter<N>.csv(. _Req/_Snp)` | `CS_NUM/Node_list/Topology/Link` |
| `parameter_AI_*/ring_cfg/Network_parameter_common.csv` | `etagReserveCycle`（仅 top）、`inoutStatWinSize/Num`、`flowCtrl*`（top） |
| `parameter_AI_*/ring_cfg/port_*.toml` | `TPortConfig` 全部字段 |
| `parameter_AI_*/ring_cfg/nixbar_*.toml` | Xbar 模式/缓冲/权重 |
| `parameter_AI_bottom/daw.cfg` | 3DIO / D2D / D2U 的 ID 列表、链路、PG、Xbar 开关 |
| `parameter_base/sllc_d{2d,2u}_common.toml` | SLLC 位宽、PHY 频率、buffer/credit、ring↔SLLC 时延 |
| `parameter_base/3Dio.cfg` | 3DIO 频率/资源池/子通道/credit |
| `parameter_AI_*/TopologyAndIDMap.cfg` | 时钟、频率比、flit 最小尺寸、端口列表、`stars_port_id/ts_port_id` |
| `parameter_AI_bottom/hha.conf`、`L2Buf.csv` | HHA/L2Buf 参数 |

### 12.2 复算脚本（推荐给实现者）

```python
# expand a ConnectDev row into ring NIs
def expand(dev):
    tok = dev.tokens[3:-1]                    # drop "ConnectDev KIND ID" and cfg path
    kind = dev.kind; port = dev.port
    if len(tok) == 12: nis = [tok]
    elif len(tok) == 24: nis = [tok[:12], tok[12:]]
    return [(int(a), int(b), c) for ni in nis for a, b, c in zip(ni[0::3], ni[1::3], ni[2::3])]

# one TCROSS per (ring, cs); NI slot from 'UP'/'DOWN'
# 3DIO: for each '3Dio_link_connect s si t ti buf bport' with s==0:
#   bottom ids 0x100+si and 0x101+si come from expand() of the matching ConnectDev rows
#   top: die t, 3DIO port 0x50+ti, COC group buf
```

复算输出应与 §3.4 的校验清单、§8 的所有表一致；SVG 中每个 H 卡/V 卡/表格都由同一脚本生成（。

### 12.3 一致性约定

- die0 的 3DIO 链路：`i` 与 `0x100+i`/`0x101+i` 的对应关系是 **配置事实**（`manyring.csv` 的 48 个 H 行 0x100–0x12f 与 48 个 V 行 0x101–0x130，H/V 按同一链路索引交错）；top 侧端口 `0x50+tgtIoId`。
- die7 只作为 D2D 对端出现；不展开它的 28 环细节（与 die0 完全同构，对端 SLLC 为 `31−i`）。
- 本机重算（已核对）：`ConnectPoint`=192、`ConnectDev`=241、D2D=32 行 / 28 链、D2U=16 行 / 10 配置链、`3Dio_link_connect`=48、bottom `CS_NUM` 合计 840、top `CS_NUM` 合计 42。

## 13. 覆盖性核对清单（die0–die6 与两文件一致性）

| # | 检查项 | SVG 中位置 | Markdown 中位置 | 期望 |
|---|---|---|---|---|
| 1 | die0 28 环（H0–11、V12–27） | H 卡 H0/1…H10/11（6 张，双 lane 同卡）、V 卡 V12/13…V26/27（8 张，双 lane 同卡） | §8.2 逐环 CS/NI；§8.11 逐 CS 设备 | 28 环全部出现 |
| 2 | bottom 840 CS | 每卡标 CS 数；统计框 840 | §8.2 | 合计 840 |
| 3 | bottom 434 NI | 统计框 434 | §8.2 | 193×2+48 |
| 4 | 241 个 bottom 设备 | 汇总框 | §8.3/8.4/8.5/8.6/8.7 | 96 3DIO + 96 HA + 32 D2D + 16 D2U + 1 STARS |
| 5 | 48 条 3DIO 链路 | 3DIO 表 48 行 | §8.5 48 行 + §7.3 die1 配对 | 48 行，H=`0x100+i`、V=`0x101+i` |
| 6 | 96 HA | HA 表 8 组×12 | §8.4 | 组数 8、总 96 |
| 7 | 32 D2D / 28 链路 | 1x1 表 32 行 | §8.6 | 32 行、28 条链、4 个 PG |
| 8 | 16 D2U / 10 外部链路 | 1x1 表 16 行 | §8.7 | 16 行、10 条配置链、0 条实例化 |
| 9 | 1 STARS | V 卡 V12/V13 CS4 | §8.9 | V12/V13 各 1 个 NI |
| 10 | 192 ConnectPoint | 汇总 + 摘要表 | §8.8 全 192 行 | cc 96 + cw 96 |
| 11 | top die1–6：2 环×21 CS、36 个 1x1 | top 面板 | §7.2 逐 CS | 每环 18 NI，CS9/10/20 空 |
| 12 | 每环时延 | 逐环时延直方图 | §9.2 | dat/req/第 4 列分布一致 |
| 13 | 机制 | 机制面板（i-tag/e-tag/L1/L2/cbusy） | §10 | 参数与伪代码一致 |
| 14 | 性能 setup | 性能 setup 框 | §9 | 频率/时延/带宽/缓冲/credit 一致 |
| 15 | 未展开 die7–13 | 汇总框“dies are replicas” | §0/§1.1 | 不出现 die7–13 的独立拓扑 |

自检命令（从导出目录运行；任一结果不符以配置为准回查）：

```bash
cd esl/TOP/top_Davinci/export_dv200_12top_2bot
grep -c '^ConnectPoint' parameter_AI_bottom/ring_cfg/manyring.csv                     # 192
grep -c '^ConnectDev' parameter_AI_bottom/ring_cfg/manyring.csv | awk '{print}'       # 241
grep '^ConnectDev D2D_SLLC' parameter_AI_bottom/ring_cfg/manyring.csv | wc -l          # 32
grep '^ConnectDev D2U_SLLC' parameter_AI_bottom/ring_cfg/manyring.csv | wc -l          # 16
grep -c '^sllc_d2d_link_connect' parameter_AI_bottom/daw.cfg                           # 28
grep -c '^3Dio_link_connect' parameter_AI_bottom/daw.cfg                               # 48
awk '/^CS_NUM/{s+=$2} END{print s}' parameter_AI_bottom/ring_cfg/Network_parameter{0..27}.csv   # 840
awk '/^CS_NUM/{s+=$2} END{print s}' parameter_AI_top/ring_cfg/Network_parameter{0,1}.csv       # 42
grep -c '^| [0-9]\+ | 0x10' DV200_NOC_TOPOLOGY.md                                     # 3DIO 48 行（见 §8.5）
```

## 14. 待确认项（资料不足/存在冲突）

以下条目**没有在仓库中找到单一权威结论**，实现时不要自行补全；建议向模型 owner 确认。

1. **H/V 命名方向冲突**
   - 代码/配置：`Hring_cnt 12`，`isHRing(id) = id < 12` → ring0–11 = H-Ring，ring12–27 = V-Ring。
   - `arch_site/docs/overview_zh.md` 的版图视角把 0–11 叫“垂直环带”、12–27 叫“水平环带”。
   - 需确认：物理方向是否与逻辑命名相反，还是文档笔误。
2. **IO die 14/15 是否应在其他导出中实例化**
   - `soc_md.cfg` 的 `number_of_die 14` 不包含 14/15；但 `daw.cfg` 的 `domain_die_id_list` 和 `sllc_d2u_pg_list` 引用了它们。
   - 本导出中 D2U 外部链路被跳过；die0 ring 的 16 个 D2U 端口仍存在并接 L0/L1 Xbar。
   - 需确认：12top_2bot 是否本来就无 IO die；若要有 IO，应使用哪个 `number_of_die/die_type`。
3. **HHA 实例数与 ring HA 端口数**
   - `manyring.csv` 只有 96 个 HA ring 端口（0x200–0x25f）；`daw.cfg` 的 `Cube_DAW_entry` 写 188 个 HHA（96 + 92 个 0x702xx）；`hha.conf` 注释 “12 DHA, 3 L2Buf per DHA”。需确认 0x702xx 的语义与 96↔188 的映射。
4. **`Link` 第 4 个参数语义**
   - `Link (CS i p) (CS j q) <latency> <weight>`：第 3 个是时延（代码只用它，`TRingConfig.cpp` 的 `m_linkLatencyList`）；第 4 个在非闭合边为 3–50、在闭合边为 0。
   - 文档未定义；需确认它是“方向/端口号/权重”中的哪一个（本文只把它当权重，不参与 latency）。
5. **L3 / Taishan CPU / TS 端口未出现在 `manyring.csv`**
   - `l3_tag_port_list 0x290 0x291`、`l3_dat_port_list 0x294 0x295`、`ts_port_id 0x488` 没有 `ConnectDev`。需确认它们是否完全不经 Ring。
6. **top 侧 3DIO 与 COC IO_PORT 的精确映射**
   - 本文按 `3Dio_link_connect` 的 `bufId` 推得：top 3DIO 端口 `0x50+i%8` → COC 组 `i%8`。`SoC_MD.cpp` 用 `m_coalesceBufList.at(bufId)`，但未打印映射。需确认 `bufId` 是否严格等于 COC 实例下标。
7. **物理版图位置**：概念图/`floorplan.js` 不是 ESL 配置；本文不复现物理坐标。
8. **D2D/D2U 未用 ID 与 PG 打印**
   - D2D：`sllc_d2d_pg_list 0 0 8 16 24` 是十进制 0/8/16/24（`0x00/0x08/0x10/0x18`）；参考 SVG 的 `0x00 0x08 0x16 0x24` 是打印错误。
   - D2U：0x20、0x26、0x2c–0x2f 没有外部链路（ring NI 仍存在）。需确认是预留、降级 lane 还是裁剪。
9. **top die 是否有 D2D SLLC**：本导出 top `manyring.csv` 无 SLLC，跨 die 走 3DIO/COC。需确认这与硬件一致。
10. **`number_of_die` 与 `die_type` 项数 / domain 列表不一致**：14 vs 域列表 16（含 14/15）。需确认是“AI 14 + IO 2 单独配置”还是未同步。
11. **D2U 外部链路的编号语义**
    - `daw.cfg` 的 `sllc_d2u_link_connect 0 1 0 14 0 0`：第 4 个数（1/2/…/11）是 **SLLC 实例号**，而 `manyring.csv` 的 D2U 端口号是 `0x20+n`；本文按 `srcSllcId` 直接索引 `D2U_SLLC` 列表（顺序与端口号 0x21..0x2b 一致）。
    - 需确认：`sllc_d2u_num_per_die 12` 与 ring 上 16 个 D2U 端口的对应关系（Xbar 只用前 12 个）。
12. **3DIO H/V 端口是否必须成对同 i**：配置中 `0x100+i` 与 `0x101+i` 同 i，但两者物理是两个端口、CS 不同；需确认这不是“两个独立 3DIO 链路”而是同一链路的 H/V 两个出口（本文按同一链路处理）。
13. **D2D Xbar 输入映射**：`SoC.cpp` 注释给出 `xbar k 的 lport0/1 = sllc 2k/2k+1`；PG 时 `nixbar_dis_rport*` 的选型和 `nixbar_dis_rport1.toml` 不存在（只有 `rport0`）——bottom 的 PG=8/24 会使 `sllc1_dis` 触发 `nixbar_dis_rport1.toml`，需确认是否回退。
14. **`3Dio_link_connect` 的 `coalesceBufId` 与 top COC 实例下标是否一致**（同 §14-6）。
15. **`Link` 的 `_Req/_Snp` 文件与基文件关系**：`*_Req.csv`/`*_Snp.csv` 是 req/snp 的逐跳时延；**rsp** 无单独文件（实现按 dat 基文件处理，或确认 `rsp` 是否应为 `_Req` 的副本）。
16. **bottom 的 `etagReserveCycle` 缺失**：`parameter_AI_bottom/ring_cfg/Network_parameter_common.csv` 未配置该项，`TRingConfig` 的 `reset()` 也未显式赋值。本文按“构造函数初值 0”处理（预留只有 tag 时间与 oneCycleLatency 同拍时才可能成功）；需确认硬件是否等价于 top 的 10。
17. **SLLC 有效带宽**：`txPLD` 是发送 PLD 位宽（含 CHI 头/控制/编码），不是“每 SLLC 的有效 CHI 带宽”。需要 `T3_SLLC` 的编码/拼包模型才能给准确 GB/s；本文只给名义字节率。
18. **L2 swap 在 RBRG 上的实际启用**：`l2SwapEn=true`，但 `l2SwapEnterByIngress/Egress` 在本导出 `port_ChangeRing_cc/cw.toml` 中未显式写（默认 false）。需确认 L2 是否按硬件“周期/条件”在某些场景必须生效（见 §10.5 末尾的开关表）。
19. **`l1SwapIngressTh=32` 的单位**：公式用 `l1SwapIngressTh * 8` 个周期作为窗口（即 256 周期），而 `l1SwapIngressTh` 本身名为“阈值”；本文按代码公式解释（见 §10.5.4）。
20. **`3Dio` 频率与 NoC 频率不同的跨频域**：3DIO 2.5 GHz vs bottom NoC 1.8 GHz（top 2.5）。跨频域通过 Bridge/NI 的 `m_freqDivision` 还是异步 FIFO 实现，需确认（本模型里 `TBridge::m_freqDivision` 支持分频；3DIO 侧的异步缓冲不在 Ring 包内；3DIO 跨 die 聚合位宽配置未给出，带宽无法从配置严格算出）。
21. **D2D 只连接一个方向（只列了 die0→die7，没有 die7→die0 的行）**
   - `daw.cfg` 只有 28 行 `sllc_d2d_link_connect`，全部是 `srcDie=0 → tgtDie=7`；没有 `7 → 0` 的显式行。需确认反方向流量是否由对端 SLLC 对称端口承载（同一条链路双向），还是配置遗漏。实现时按“同一条物理链路双向”处理并在 trace 中核对。
22. **D2D 链路指向 die7 的 PG SLLC**
   - 28 条链路的对端是 die7 的 `31−i`；die7 的 `sllc_d2d_pg_list 7 4 12 20 28` → die7 的 PG = 4/12/20/28，对应 `0x04/0x0c/0x14/0x1c` 四条链路的目标。需确认这 4 条在硬件上是否被 power-gate（没有对端）；本文按配置“建立链路”处理。
23. **`sllc_d2d_link_connect` 第 3/6 列的端口号是否必须等于 SLLC 编号**
   - 本导出每一行 `srcPortId = srcSllcId`、`tgtPortId = tgtSllcId`；需确认这是 `port_id` 而非“1x2 桥的第几个端口”。

24. **`TDaw` 模块接口与实现归属**
   - 本文已确认：`TDaw` 在 `esl/MODEL/Utility/`，由 `TBridge` 读取 `m_pSocCfg->m_pDaw` 的端口表/掩码/detour 比例；其自身只做地址交织与端口判定，不持有 flit 队列。
   - 需确认：`Utility/TDaw.h++` 与 `UB/common_inc/TDaw.h++` 是否为同一实现（UB 侧可能另有裁剪版）；以及 PA 路由（`getPaPort`/`getPaPortIdx`）与 ring 侧 `m_routerMap` 的职责边界。

## 15. 参考图与已确认的差异（`bottom_die_noc_topology_en.svg`）

| 项 | 参考图 | 本配置（权威） | 处理 |
|---|---|---|---|
| 3DIO 面板 `fp3d` | 48 个 fp3d，但 H/V 配对用相邻 idx（h 目标差 2 CS） | `0x100+i`（H）/`0x101+i`（V），CS 由 `manyring.csv` 给出 | 本图/本文按配置；不照抄 |
| D2U 设备 | 只标 0x20–0x29（10 个） | 16 个 D2U_SLLC（0x20–0x2f），其中 10 个有外部链路 | 本图/本文 16 个 |
| label 形式 | `0x21@18D/16 ->IO14`（CS/端口歧义） | ring/CS/port 分开列 | 本图/本文分开 |
| 840 CS / 192 RBRG | 840 / 192×2 端 | 840 / 192×2 端（每端 6 NI） | 一致 |
| dev 235 | 235 | 241 设备 ID（其中 6 个是 3DIO 的第二个 ID：48 链路 ×2 = 96 个 ID） | 参考图把 3DIO 链路按 48 计，设备 ID 按 96 计；本文两者都给 |

---
