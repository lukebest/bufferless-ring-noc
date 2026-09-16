# Bufferless Ring NoC — CHI 多环片上网络周期级模型

> `zjc-tryrun` 外部仿真入口：[中文](README.ch.md) · [English](README.en.md)。原模型文件保持不变；已验证范围和已知失败见[复跑记录](docs/ch/tryrun-results.md)。

CHI 协议多环片上网络（Ring NoC）的 **cycle-approximate / cycle-based ESL 模型**，用 C++ 编写，以 SystemC 时间轴为基准，编译为 `libChiRingFabric.so`，作为 SoC 全系统性能模型中的互联结构（fabric）子模块。

代码命名空间统一为 `totem_v2_chi_ring`，IP 名为 `ChiRingFabric`。

## 核心特征

| 特征 | 说明 |
|---|---|
| **Bufferless ring** | 环路上没有存放 flit 的队列。每个方向每拍只有一个"槽位"（`m_sendFlit`），环上过路 flit 天然占据该槽位，本地注入只能抢空槽 |
| **双向环** | 每个节点有 CC（逆时针 / 左）与 CW（顺时针 / 右）两条独立 highway |
| **通道独立** | Req / Rsp / Snp / Dat 四个 CHI 通道各自实例化一套完整的环，互不共享资源；每通道还可再拆 sub-channel |
| **多环互联** | 环之间通过成对的 RBRG（Ring Bridge）NI 直连，构成 H 环 / V 环网格 |
| **两相（两阶段）求值** | `work()` 做组合逻辑与仲裁决策，`xfer()` 做寄存器搬移，避免同拍竞争 |
| **丰富的防饿死机制** | i-tag、e-tag、leaf-tag、change-ring 预留槽、U-turn、L1/L2 swap、环上反压流控 |
| **配置驱动** | 拓扑（CSV 风格）+ 端口策略（TOML），无需改代码即可换拓扑与仲裁策略 |

## 目录结构

```
include/          18 个头文件（约 2.6k 行）
  chi_ring_common.h      NetworkFlit / PortID_t / credit / NetworkFlowCtrl / PRBS11，枚举定义
  common.h               位操作宏、Floyd 最短路（单路径 + 多等价路径）
  TMultiRing.h           顶层容器：多环、路由表、设备接入
  TRing.h / TNetwork.h   环 / 单通道网络
  TCrossStation.h        节点（router）
  TCsHighWay.h           环上数据通路（关键）
  TNetworkInterfaceBase.h  NI 基类：缓冲、credit、swap、流控（最大的头文件）
  TNetworkInterface.h      设备侧 NI：路由决策
  TNetworkInterfaceRbrg.h  跨环 NI
  TNetworkInterfaceXbar.h  SLLC 侧 pipe/crossbar
  TBridge.h / TSchedulerBridge.h  CHI 设备适配器与其调度器
  TReserveState.h        e-tag 预留状态机
  TRingConfig.h / TCsConfig.h / TPortConfig.h  三级配置
  power_monitor.h        空文件（占位）
src/              16 个实现文件（约 9.7k 行）+ Makefile
lib/              构建产物输出目录（.gitkeep）
```

## 架构总览

### 对象容器层次

```mermaid
graph TD
    MR["TMultiRing<br/><i>顶层：多环容器 + 全局路由表</i>"]

    MR --> RING["TRing × ringCnt<br/><i>一个物理环</i>"]
    MR --> MBR["m_manyBridgeList<br/>1×2 同 die bridge"]
    MR --> SBR["TSchedulerBridge<br/>1×2 跨 die bridge"]

    RING --> NET["TNetwork × channel × subChannel<br/><i>单通道环实例</i>"]
    RING --> BR1["m_bridgeList<br/>1×1 bridge"]

    NET --> RCFG["TRingConfig<br/>拓扑 / 链路延迟 / 预留槽"]
    NET --> CS["TCrossStation × nodeNum<br/><i>环上节点</i>"]

    RCFG --> CCFG["TCsConfig × nodeNum<br/>路由表 / 方向 / U-turn"]

    CS --> HW["TCsHighWay<br/><i>CC/CW 双向数据通路</i>"]
    CS --> NI["m_niList[UP, DOWN]<br/>最多 2 个本地 NI"]

    NI --> NID["TNetworkInterface<br/>设备侧"]
    NI --> NIR["TNetworkInterfaceRbrg<br/>跨环侧"]

    NID --> PCFG["TPortConfig<br/>缓冲 / 路由策略 / swap"]
    NIR --> PEER["m_rbrgNi ⇄ 对端环的 RBRG NI"]

    SBR --> BRX["TBridge"]
    MBR --> BRX
    BR1 --> BRX
    BRX --> NIM["NIs[niPort][channel][sub]<br/>→ TNetworkInterface"]
    NIM -.-> NID

    style MR fill:#e8f0fe
    style HW fill:#fde8e8
    style NID fill:#e8f8ec
    style NIR fill:#e8f8ec
    style BRX fill:#fff4e0
```

要点：**通道不是 flit 上的字段，而是独立的对象树**。`m_networkList[Req][0]` 与 `m_networkList[Dat][0]` 是两套完整、独立的 CrossStation + Highway + NI，只有 `TBridge` 把它们汇聚到同一个 CHI 设备端口上。

### 单节点数据通路

```mermaid
graph LR
    LCS["左邻 CS<br/>highway"]
    RCS["右邻 CS<br/>highway"]

    subgraph HWB["TCsHighWay (本节点)"]
        BUFCC["m_highWayBuf[CC]<br/>延迟线 cap = inLat+1"]
        SLOTCC(("m_sendFlit[CC]<br/>唯一槽位"))
        SLOTCW(("m_sendFlit[CW]<br/>唯一槽位"))
        BUFCW["m_highWayBuf[CW]<br/>延迟线"]
    end

    NIU["NI — UP"]
    NIDN["NI — DOWN"]
    BRG["TBridge"]
    DEV["CHI 设备<br/>CPU / HA / SLLC / 3DIO ..."]

    LCS -->|storeFlit CC| BUFCC
    BUFCC -->|"getFlit: ready_time ≤ now"| SLOTCC
    SLOTCC -->|xfer_phase| RCS
    RCS -->|storeFlit CW| BUFCW
    BUFCW -->|getFlit| SLOTCW
    SLOTCW -->|xfer_phase| LCS

    SLOTCC -.->|"eject: tryWayToLocal"| NIU
    NIU -.->|"inject: tryLocalToWay"| SLOTCC
    SLOTCW -.->|eject| NIDN
    NIDN -.->|inject| SLOTCW

    NIU <--> BRG
    NIDN <--> BRG
    BRG <--> DEV

    style SLOTCC fill:#fde8e8
    style SLOTCW fill:#fde8e8
```

**链路延迟建模**：发送侧 `work_phase` 给 flit 打上 `ready_time = now + m_outLatency[dir]`，`xfer_phase` 把它 push 进邻居的 `m_highWayBuf[dir]`；接收侧 `getFlit()` 只在 `front()->ready_time <= now` 时才 pop。延迟完全由 `ready_time` 表达，circular_buffer 的容量 `inLatency+1` 只是在途窗口。入向延迟与出向交叉（`ccIn = cwOut`），对应同一根双向物理链路。

### 每拍执行相位

```mermaid
sequenceDiagram
    participant K as SoC 内核 (TUnit)
    participant R as TRing
    participant N as TNetwork
    participant C as TCrossStation
    participant I as NI
    participant H as TCsHighWay
    participant B as TBridge

    Note over K: ===== work() 相：组合逻辑与仲裁 =====
    K->>R: work()
    R->>N: work()  (仅推进环时间)
    R->>C: work()
    C->>I: pre_work()  ← 消化上一拍 xfer 的缓冲/credit
    C->>H: work_phase()
    Note right of H: arbitration()<br/>→ getFlit / isTgtCs<br/>→ updateMergeInfo / setCandidate<br/>→ tryWayToLocal / tryItag / tryLocalToWay<br/>arbitrationFc / mark_lvl2_swap / updateLeafTagStatus<br/>→ 打 ready_time
    C->>I: work()
    Note right of I: updateSwapState / updateInputCredit<br/>tryClearEtag / workFc / 统计
    R->>B: work()
    Note right of B: storeFlitFromOutside<br/>sendCredit / sendFlitOutFromNI

    Note over K: ===== xfer() 相：寄存器搬移 =====
    K->>R: xfer()
    R->>N: xfer()  (周期性 print_perf_log)
    R->>C: xfer()
    C->>H: xfer_phase()
    Note right of H: m_sendFlit → 邻居 m_highWayBuf
    C->>I: xfer()
    Note right of I: RBRG: 跨环搬移到对端 NI<br/>设备 NI: xferFc
    R->>B: xfer()
    Note right of B: preXfer: pick_NI_to_insert<br/>→ pushFlitToIn / updateCredit<br/>→ getFlitFromNI<br/>xfer_phase: 采样设备 credit
```

`pre_work()` 存在的唯一原因：`TCsHighWay::work_phase()` 的仲裁需要看到**上一拍 xfer 写入的**入向缓冲和 merge 计数。所以顺序被固定为 `NI.pre_work → Highway.work_phase → NI.work`，而不是 NI 与 Highway 各自独立走完三相。

### flit 的一生

```mermaid
graph TD
    A["CHI 设备发出 Req/Rsp/Snp/Dat flit"] --> B["TBridge::storeFlitFromOutside<br/>new NetworkFlit(chiFlit)"]
    B --> C["initializeRoutingInfo<br/>查 m_routerMap[ch][src][tgt] → TRouter*<br/>跨 die 时 getPaPort 选出 die 出口"]
    C --> D["TBridge::preXfer → pick_NI_to_insert<br/>1×2 时按 dual-ring credit / RR / adapt 选 NI"]
    D --> E["TNetworkInterface::pushFlitToIn<br/>分配 flitID、定方向 outport_id<br/>算本环 m_tgtCs / m_tgtAllCs / m_tgtport"]
    E --> F["入向缓冲：share pool → split FIFO → inputHead"]
    F --> G{"Highway 槽位空？<br/>或可抢预留槽/i-tag/leaf-tag？"}
    G -->|否| H["注入失败<br/>累计 fail 计数 → 可能打 i-tag / 触发 swap / 发流控"]
    H --> G
    G -->|是| I["注入成功：占据 m_sendFlit[dir]"]
    I --> J["逐跳绕环<br/>每跳 ready_time += outLatency"]
    J --> K{"isTgtCs：<br/>本 CS 的位在 m_tgtCs 中？"}
    K -->|否| J
    K -->|是| L{"canSendFlitToLocal<br/>目标 NI 出向有槽？"}
    L -->|否| M["弹出失败<br/>打 e-tag 预约槽位 / 置 can_uturn<br/>继续绕环（looped_times++）"]
    M --> J
    L -->|是| N{"目标 NI 类型"}
    N -->|设备 NI| O["进入 m_outputBufList<br/>→ TBridge::getFlitFromNI<br/>→ sendFlitOutFromNI → CHI 设备"]
    N -->|RBRG NI| P["pushFlitToOut：routerLevel++<br/>重算下一环的 tgtCs / 方向"]
    P --> Q["RBRG::xfer：对端有 credit<br/>→ reInitializeNetworkFlit<br/>→ 对端 pushFlitToInBuffer"]
    Q --> F

    style G fill:#fde8e8
    style L fill:#fde8e8
    style Q fill:#e8f0fe
```

## 模块职责

| 类 | 行数(h+cpp) | 职责 |
|---|---|---|
| `TMultiRing` | 163 + 1756 | 顶层。读多环配置、建环、建 RBRG 对、Floyd 算环间距离、生成全局路由表、`connectDevice` 接入 CHI 设备、运行期目标 CS 掩码解析、组播/DMT 目标裁剪 |
| `TRing` | 58 + 102 | 一个物理环。持有 `[channel][sub]` 的 `TNetwork`，按序 tick 网络、节点、1×1 bridge |
| `TNetwork` | 73 + 377 | 单通道环实例。`constructRing()` 建节点并互连（HalfRing 自环 / FullRing 闭合），注入 change-ring 预留槽与静态 leaf-tag 槽，性能日志 |
| `TCrossStation` | 85 + 485 | 节点。编排 `pre_work → highway.work_phase → NI.work`，`calOutputDirection` 查本 CS 路由表，`createNi` / `createRbrgNi` / `initRbrgSlot`，性能计数快照 |
| `TCsHighWay` | 180 + 1470 | **环上数据通路**。双向槽位仲裁、eject / inject、i-tag / leaf-tag / 预留槽 / U-turn / L2 swap 标记、流控包转发、忙闲与失败统计 |
| `TNetworkInterfaceBase` | 367 + 1256 | NI 基类。三级入向缓冲 + credit、出向 merge、e-tag、L1/L2 swap 状态机、令牌桶流控、cbusy、统计 |
| `TNetworkInterface` | 69 + 785 | 设备侧 NI。**方向选择与所有路由策略**（最短路 / adaptive / ratio-WRR / HA / SLLC / UB 动态 / busy-direction / highway redirect）、DAT 组播拆分、DMT 目标优化 |
| `TNetworkInterfaceRbrg` | 59 + 386 | 跨环 NI。成对直连，`pushFlitToIn` 断言禁用（只能从 highway 弹出进入），`reInitializeNetworkFlit` 重置环内状态，索引池式 merge 输出 |
| `TNetworkInterfaceXbar` | 185 + 910 | SLLC 侧 CHI pipe / crossbar。PIPE 1:1 直通，CROSSBAR 私有+共享缓冲 + 目标仲裁；inter-SLLC 低功耗动态 Tx/Rx 门控与排空检测 |
| `TBridge` | 105 + 747 | CHI 设备适配器。CHI flit ⇄ NetworkFlit、路由信息初始化、多 NI 选择、credit 协议、设备/环频率比（`m_freqDivision`） |
| `TSchedulerBridge` | 41 + 54 | 为不归属任何单一 `TRing` 的 1×2 / 跨 die bridge 提供统一 tick（`m_token` 目前未使用） |
| `TReserveState` | 50 + 122 | e-tag 状态机：tag / check / grant / clear，`maxReserveSlots = 1` |
| `TRingConfig` | 120 + 489 | 环级配置解析 + `generateCsConfig()`（Floyd 算环内最短路、生成每 CS 路由表与绕环周期） |
| `TCsConfig` | 83 + 103 | 每 CS 的派生配置（路由表、链路延迟、绕环方向、U-turn），非文件驱动 |
| `TPortConfig` | 177 + 309 | 每端口 TOML 配置：`[common]` 打底 + `[req]/[rsp]/[snp]/[dat]` 覆盖 |

## 关键机制

### 无缓存环的注入/弹出仲裁

`TCsHighWay::arbitration()` 不是一个统一的 RR 仲裁器，而是**结构化优先级**：

1. **U-turn 节点**（`m_isUturn`）：只执行 `tryUTurn()` 并立即返回，不弹出、不注入、不打 tag
2. **`m_canInsertAfterRemove || m_directConnect`**：先 eject 后 inject。成功弹出会把 `m_sendFlit` 置空，本地注入同拍即可填补这个空洞
3. **默认**：先 inject 后 eject。注入看到的是环上原有占用者；即使随后弹出腾空，本拍也不再利用

本地两个端口（UP / DOWN）之间用 `m_localInputTokenList[dir]` 做 RR：上次的赢家排在最后尝试。

**"环上流量恒胜"**：当 `m_sendFlit[dir]` 持有一个 `valid` flit 时，本地注入无法覆盖它。唯一能进入非空槽位的三种情况，占用者都必须是 `valid == false` 的占位 flit：

| 途径 | 条件 |
|---|---|
| L1 swap 抢占 | NI 处于 `m_l1SwapState`，占用者无效 |
| `tryRbrgSlotProcess` | 占用者是未被使用的 change-ring 预留槽，且 `canUseResvervedSlot` 匹配设备类型/zone/CSID/RingID |
| `tryLeafTagProcess` | 占用者是无效的动态 leaf-tag 槽，且注入方设备类型为 COC |

### 防饿死机制对比

| 机制 | 保护对象 | 原理 | 状态载体 |
|---|---|---|---|
| **i-tag** | 注入饿死 | 注入连续失败达 `itagThreshold × 2` 拍后，在**过路 flit** 上打 `sender_tagged` 标记。该 flit 绕环一周弹出后变成无效占位，回到本 CS 时 `tryItagProcess` 让等待者顶上 | `NetworkFlit` 标志位 + 每 highway 一个 `m_haveItag` |
| **e-tag** | 弹出饿死 | 目标 NI 出向满时，环上 flit 用 `tryToTag` 预约一个出向槽位；NI 每次 `popFlitFromOut` 时 `grantReserveSlot`，在预计的绕环回归时刻前 `m_etagReserveCycle` 拍把槽位真正锁住 | `TReserveState`（每 NI 一个，`maxReserveSlots=1`） |
| **静态 leaf-tag** | 特定设备注入 | 建环时在指定 CS 预置无效占位 flit，只有 COC（AI top die）/ SLLC_D2U（IO die）能消费 | `is_sta_leaf_tagged` + `changeRingCanUseFlagList` |
| **动态 leaf-tag** | 注入饿死（自适应） | 滑窗统计注入失败率，按 `m_dyn_leaf_tag_th[]` 带迟滞地升/降等级，等级决定本 highway 应打的 tag 数量 | `m_input_fail_cycle_list` + 等级机 |
| **change-ring 预留槽** | 跨环 / 特权设备注入 | 建环时按配置预置无效占位 flit，限定可用设备类型（RBRG / CPU / 3DIO）、目的 zone、甚至限定 CSID 或目标 RingID | `changeRingReserved*` 字段族 |
| **U-turn** | 弹出失败后的滞留 | 专门的 U-turn 节点在两个方向**都**允许掉头时，交换 CC/CW 槽位内容，最多 3 次 | `can_uturn` / `uturn_times` |
| **L1 swap** | 注入饿死 / 出向背压 | NI 强制只走某一方向，且"一进一出"——只有该方向有本地目的 flit 时才允许注入；允许注入到错误方向绕远路 | `m_l1SwapState` |
| **L2 swap** | 长期拥塞 | 给在途 flit 打 `m_secSwapFlag`，并 OR 入通往 swap main ring 的额外目标 CS，让流量改道其他环疏散 | `m_l2SwapState` + `mark_lvl2_swap` |
| **环上流控** | 全局拥塞 | NI 把注入失败率映射成 `m_fcValue` 等级，封装进 `NetworkFlowCtrl` 沿环广播（`m_fcSpreadCnt` 为跳数预算）；收到方用令牌桶限制注入速率 | `m_flowCtrlTable` + `m_tokenBucketFc` |

### NI 入向缓冲三级结构

```mermaid
graph LR
    DEV["TBridge<br/>pushFlitToIn"] --> SH["share buffer<br/><i>共享池</i><br/>m_shareBuffer[]<br/>+ 空闲索引表<br/>+ 每方向已用索引队列"]
    SH --> SP["split buffer<br/><i>方向私有 FIFO</i><br/>m_splitBuffer[CC/CW]"]
    SP --> HD["input head<br/><i>1 拍注入寄存器</i><br/>m_inputHead[CC/CW]"]
    HD --> ARB["candidateArb<br/>→ peek/popCandidate"]
    ARB --> HWY["TCsHighWay"]

    style SH fill:#e8f0fe
    style SP fill:#e8f8ec
    style HD fill:#fff4e0
```

四种形态由 `m_shareBufferEn` / `m_singleSplitEn` / `m_doubleSplitEn` 组合决定（单/双 split 互斥）：share-only 走 share→head；double-split+share 走全三级；head-only 直接进 head。share 池的特点是同一个物理槽位的索引可以同时挂在 CC 和 CW 两个已用队列上（`m_broadcastSplitEn`），实现一份存储、两个逻辑待发方向。

Credit 归还有延迟（`m_crdReadyTime`，默认 2 拍），用 `m_crdRdyTimeForShare/Split` 排队建模。`TBridge` 对外通告的 credit 是所有挂接 NI 的**最小值**。

`candidateArb` 的方向选择优先级：单侧有效（可被 `m_inputHighwayRedirectEn` 改道）> i-tag 命中 > L1 swap 强制 > 空闲 highway > 占用率高者（`m_busyDirectionEn` 加偏置）> 上次方向取反。

### 出向 merge

两条 highway 弹向同一个 NI 输出 FIFO。`updateMerge()` 用**上一拍**的进出计数派生出 `m_isOutFull` 和 `m_mergeRR` 两个状态，`noReservedBuf(dir) = m_isOutFull || (m_mergeRR && dir != m_rrMergeDirection)`，从而保证两个方向不会在同一拍抢占最后几个槽位。`noReservedBuf` 为真时，环上 flit 只能走 e-tag 路径。

## 路由体系

### 三层地址

```mermaid
graph TD
    P["CHI portId<br/><i>catDiePortId(die, 端口号)</i>"] --> R["TRouter<br/>m_routerPath[路径][跳] = TRouterNode(ring, cs, port, direction)<br/>m_priDist / m_secDist / m_selectId / m_vringDetourIdx"]
    R --> M["uint64_t CS 位掩码<br/>m_tgtCs      本环优选弹出 CS<br/>m_tgtAllCs   本环全部可接受 CS<br/>m_tgtport    该 CS 用 UP(0) 还是 DOWN(1)"]
    M --> D["每 CS 路由表<br/>TCsConfig::m_routeTableMap[tgtCs] → 出端口"]

    style M fill:#fde8e8
```

`m_tgtCs` 等是 `uint64_t` 按 CS id 的位掩码，因此 **`CS_NUM ≤ 64`（代码中有断言）**。`isTgtCs()` 命中优选 CS 后会执行 `m_tgtCs = m_tgtAllCs`，把所有等价目标解锁为合法弹出点。

### "跳"= 换环次数

| 类型 | 场景 | 路径节点序列 |
|---|---|---|
| **0-hop** | 同环 | `[src, tgt]` |
| **1-hop** | H 环 ↔ V 环，过一个 RBRG | `[src, conSrc, conDst, tgt]` |
| **2-hop** | V → H → V | `[src, V-RBRG, H入, H出, V-RBRG, tgt]`，限定设备类型对（HA / D2D / D2U / 3DIO / STARS / SDMAM） |
| **V 环绕行** | 相邻 V 环组，避开瓶颈 | 6 节点绕行路径，记录在 `m_vringDetourIdx` |

`m_routingStrategy1Hop`（0–4）决定 1-hop 选路时以源环、目的环、总和、H 跳还是 V 跳为主排序键；`m_routingStrategy2Hop`（0–1）同理。`SpecialRoute` / `SpecialPRBSRoute` 配置项可直接覆盖 `m_routerMap` 中的任意条目。`mrgSameGrpRte()` 把 `portIdGroup` 里等价端口的路径求并集，实现"任选其一"。

环间距离用 `common.h` 的 `MultiFloyedShortestPath`（保留所有等价首跳），边权为：同环 1、每个 `ConnectPoint` 2。因此"同环"= dist 1，"直连环"= dist 2。

### NI 侧的路由策略

优先级（非 adaptive 分支）：**ratio-WRR > HA 特殊路由 > SLLC 特殊路由 > UB 动态路由 > 最短路**。

| 策略 | 触发 | 行为 |
|---|---|---|
| ratio routing | TOML `[[channel.ratioRouting]]` 匹配 src/tgt | 2 路 WRR 在"最短方向"与"反方向"之间按权重分流 |
| HA 特殊路由 | `m_ha_special_routing` 且目的是 SLLC | 硬编码 1:2 RR（最短:反向） |
| SLLC 特殊路由 | `m_sllc_special_routing` 且目的 HA 在硬编码 ID 列表中 | 同样 1:2 RR |
| UB 动态路由 | 滑窗注入失败数 > `m_ubDynRoutingFailTh` | 强制反向，卸载拥塞方向 |
| adaptive | `m_adaptRouteFlag` | 重算本环目标；double-split 入队时按占用率差 / credit 决定改换缓冲方向 |
| dual-ring（在 `TBridge`） | 设备挂两个 NI | 优选 NI credit ≤ `LowCrd` 且另一侧 ≥ `HighCrd` 时改道；等长时 RR |
| DMT 目标交换 | SLLC_D2D 上的 DAT DMT 广播 | 比较两个目标距离，把近的换到前面先弹出 |

## 配置体系

三套独立的解析器，不是同一种格式：

| 层级 | 格式 | 解析入口 | 主要内容 |
|---|---|---|---|
| 多环 fabric | 自定义行式 token（`()` 作分隔符） | `TMultiRing::readConfigFile` | `ring_cnt` / `Hring_cnt` / `sub_channel_cnt` / `ConnectPoint`（环间 RBRG）/ `ConnectDev`（设备接入）/ `SpecialRoute` / `routingStrategy*Hop` / `portIdGroup` / `swapMainRing` / DMT 优化开关 |
| 单环拓扑 | 同上，CSV 风格 | `TRingConfig::readConfigFile` × 3 次叠加 | `CS_NUM` / `Node_list` / `Topology`（HalfRing \| FullRing）/ `Link` / `Special_Routing` / `UturnConnect` / change-ring 预留槽族 / leaf-tag / 流控 |
| 单端口策略 | **TOML** | `TPortConfig::parseToml` | 缓冲深度与使能、延迟、credit、i-tag 阈值、adaptive / dual-ring / busy-direction / UB 动态路由、L1/L2 swap 全部阈值、cbusy、`[[wrrD2uWeight]]`、`[[ratioRouting]]` |

环配置读取顺序为 `Network_parameter_common.csv` → `Network_parameter{ringId}.csv` → `Network_parameter{ringId}.csv_{Req|Rsp|Snp|Dat}`，后者覆盖前者；端口 TOML 则是 `[common]` 打底、`[req]/[rsp]/[snp]/[dat]` 覆盖。`TCsConfig` 不读文件，由 `TRingConfig::generateCsConfig()` 跑 Floyd 后派生。

配置文件本身不在本仓库内，运行期从 `TSocCfg::m_cfgPath` 下的 `ring_cfg/` 取。

## 构建

```bash
cd src
make            # → ../lib/libChiRingFabric.so
make static     # → ../lib/libChiRingFabric.a
make clean
make tile=1     # -DCONNECT_KISDON_TILE=1
pg=1 make       # 打开 -pg profiling
SOC_CFLAG="-O3 -g" make
```

**本仓库无法独立编译。** `src/Makefile` 期望它位于一棵更大的 SoC 模型源码树中（`SOC_PATH := ../../../`），依赖以下外部内容：

- 第三方：SystemC 2.3.1、Boost 1.60（`circular_buffer`）、spdlog、toml11
- 同级 IP：`chi_interface`（`CHIPort.h` / `chi_common.h` — `EChannelType` / `ENocDeviceType` / `TRouter` / `TRouterNode` / `TNoCRouterInf` / `CHI*Info` / `TSocCfg` 均在此定义）、`PMU`、`ParSim`、`Utility`（`TUnit.hpp` / `TSpdLogger.h` / `TStringTool.hpp` / `TWrrArbitor.h++` / `TDaw.h++`）、`SoC_MP_1982`、GEM5

编译宏：`-DENHANCE_RING_2=0 -DENHANCE_RING_1=0 -D RING_PERF -D RING_DEBUG`，C++ 标准 `-std=c++0x`。Makefile 里保留了多组注释掉的 `CXXFLAGS`，用于切换 perf / debug / DatCnt 日志组合。

## 可观测性

- **性能日志**（spdlog logger `RingPerf`）：`TNetwork::xfer()` 按 `get_interval("RingPerf") × nocFrequency` 周期调用 `print_perf_log()`，逐 CS 快照后输出区间值与累计值 CSV。指标包括 highway 有效占用率（`cc_out_valid` / `cw_out_valid`）、弹出失败后的绕环次数（`*_loop_cnt`）、注入/弹出失败计数、NI 进出计数、L1/L2 swap 占用拍数、输入输出缓冲的区间最大与历史最大占用、平均时延
- **调试日志**（logger `m_debugLogger`）：`RING_DEBUG` 宏控制，逐 flit 打印路由、tag、swap、流控决策
- **cbusy 回压**：`m_ejectCbusyEn`（弹出失败滑窗）与 `m_bufCbusyEn`（输出缓冲占用率分档）把 0–3 的 cbusy 值写回 CHI DAT/RSP flit

## 已知的未完成项与死代码

阅读代码时容易踩坑的地方：

| 位置 | 情况 |
|---|---|
| `TCsHighWay::tryDirectToNi` | 只有声明，无定义、无调用。direct-connect 实际实现在 `tryLocalToWay` 内联 |
| `TCsHighWay::canUTurn` | 基于距离比较的掉头判断位于 `return true` 之后，永不执行 |
| `TNetworkInterfaceBase` 流控 punish 阶梯 | `m_flowCtrlPunish` / `m_flowCtrlCreditRateEnterPunish` 从未被写入，递进惩罚算法整段被注释。当前策略是二值的：拥塞→固定 `rateBase`，否则 1.0 |
| `m_l1SwapExitByInBuffer` / `m_l1SwapInBufferTh` | 配置被解析，但 L1 swap 退出条件 3 硬编码为 `true`，检查被注释 |
| `m_inputheadBypass` | 被解析与校验，数据通路中从未使用 |
| `TNetworkInterface::m_prbs11` | `PRBS11` 成员声明后从未引用；ratio routing 的随机性来自 `std::hash` 播种的 `TWrrArbitor` |
| `TSchedulerBridge::m_token` | `resize(CHANNEL_NUM, 0)` 后从未读写 |
| `TMultiRing::getGoSwapAllRingCs` / `m_sllcOnePortBridgeList` | 有定义/声明，无调用者/无填充者 |
| `TReserveState::grantReserveSlot` | 剩余时间 `reservCycle` 为 `uint32_t`，绕环超时后会下溢 |
| `TNetworkInterfaceXbar` PIPE 模式 | 深度 12、延迟 1 为硬编码，不可通过 TOML 配置 |
| `include/power_monitor.h` | 空文件 |
| 2-hop / V 环绕行 | H 环编号（8/9/11/10）、HA 分组、SLLC ID 列表等为产品特定硬编码，非配置驱动 |
| `TMultiRing::getNisByPortId` | 只扫描 `m_bridgeList`（1×1），看不到 `m_manyBridgeList` 与 scheduler bridge |

## 术语表

| 缩写 | 含义 |
|---|---|
| CS | Cross Station，环上节点（router） |
| Highway | 节点内的环向数据通路，CC（逆时针/左）与 CW（顺时针/右） |
| NI | Network Interface，节点本地端口，占 UP / DOWN 两个位置 |
| RBRG | Ring Bridge，成对的跨环 NI（非 CHI 设备，无 TBridge） |
| flit | 环上传输单元，`NetworkFlit` 包裹一个 CHI Req/Rsp/Snp/Dat |
| i-tag / e-tag | 注入侧 / 弹出侧的槽位预约标记 |
| swap | 拥塞偏转：L1 强制单方向一进一出，L2 改道到 swap main ring |
| H 环 / V 环 | 水平环（id < `Hring_cnt`）/ 垂直环 |
| DMT | Direct Memory Transfer，一个 DAT flit 携带两个目标 |
| SLLC D2D / D2U | Die-to-Die / Die-to-Up 的 system last level cache 端口 |
| cbusy | CHI 拥塞反馈值（0–3），由 NoC 回写给设备 |
