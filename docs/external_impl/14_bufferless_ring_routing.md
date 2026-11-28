# 14 Bufferless Ring 路由方案（现状 + 外部实现）

> 适用硬件：`export_dv200_12top_2bot`（chip_version 1982，12 top die + 2 bottom die）。
> 依据：`esl/MODEL/Ring` 当前实现、12top `ring_cfg/` 配置、仓库根 `DV200_RING_SWAP_MECHANISM.md`。
> 关联文档：`01_system_config.md`（数值基线）、`03_ring_noc.md`（Ring/NoC 总体）、`09_interleaving.md`（地址与 DAW）、`12_interleaving_hw_flow.md`（DAW 执行流）、`13_ring_ni_flow_control.md`（NI 流控）。
> 本文只讨论**路由**；swap 的完整状态机、SI/LLC 低功耗保护见根目录 swap 文档，NI 流控六步见 `13`。

## 0. 结论先行

DV200 的 ring 是**准 bufferless（quasi-bufferless）**：每个 CS、每个方向只有一个“本拍输出寄存器”，链路只有固定延迟在途管线，没有可停等的动态队列。由此决定了路由方案的全部形态：

| 结论 | 现状做法 | 外部实现必须保留 |
| --- | --- | --- |
| 路由在哪算 | **源路由**：Bridge/NI 注入时查预编译表，flit 携带 `TRouter* + routeSelect + routerLevel` | 不能改成逐 CS 查表；表必须在注入时绑定 |
| 环上怎么走 | CS 只做**目标 CS 位图判断**，方向在注入时定死；命中则尝试弹出，不命中继续同方向前进 | 方向不能在环中间自适应翻转 |
| 弹不出去怎么办 | **不排队、不丢弃**：flit 继续绕环，下一圈再试；用 `eject_failed_times/looped_times` 统计 | 必须实现“绕环重试”，不能加 CS 队列 |
| 多出口 | `m_tgtCs`（首选）+ `m_tgtAllCs`（首次命中后放开）+ `m_tgtport`（UP/DOWN）+ `portIdGroup` | 位图语义和“首次命中后放开”必须一致 |
| 跨环 | 仅在 `ConnectPoint`（成对 RBRG NI）处换环：`routerLevel` 前进、按下一环重算目标位图 | 不能在任意 CS 换环；top die 没有 RBRG |
| 拥塞控制 | e-tag 预留弹出槽、i-tag/leaf-tag/RBRG slot 占位替换、L1/L2 swap 结构性避死锁 | 12top 默认只开 e-tag/i-tag 和 L1/L2；leaf-tag/RBRG slot/流控关闭 |

一句话：**路由表离线编译、flit 源路由、CS 只查位图、方向注入即定、弹出失败绕环、跨环才换段**。

## 1. “Bufferless” 的准确含义

### 1.1 存储资源清单

以单个 ring、单个 channel、单个 sub-channel 为例（下表的“每 CS”指该 ring 上的每个 CrossStation）：

| 资源 | 代码位置 | 容量/语义 | 对路由的影响 |
| --- | --- | --- | --- |
| `m_sendFlit[CC/CW]` | `TCsHighWay.h:130` | 每 CS 每方向**1 个本拍 flit**；`work_phase` 装入，未被弹出时 `xfer_phase` 必定发往邻居 | 不是可停等队列；本拍被过境 flit 占用时，本地不能注入该方向 |
| `m_highWayBuf[CC/CW]` | `TCsHighWay.cpp:59-62` | 固定延迟在途管线，容量 `ccInLatency+1` / `cwInLatency+1`；`getFlit()` 只在 `ready_time <= now` 时弹出 | 链路延迟，不是动态缓冲；深度由链路时延决定 |
| NI Share Buffer | `TNetworkInterfaceBase.cpp:83-144` | 设备 NI 的每通道共享池，深度见 `port_*.toml`；RBRG（ChangeRing）为 head-only | 真正吸收突发的地方；满了才对设备反压 |
| NI Split Buffer | 同上 | 12top 全部 `splitBufferDepth=0`、`doubleSplitEn=false` | 12top 可忽略 split 通路 |
| NI Input Head | 同上 | 每方向 1 个（`m_inputHead` cap=1） | 本拍注入候选；被挤出前不能再收 |
| NI 输出私有 buffer | `TNetworkInterfaceBase.cpp:619-660` | 每方向 `m_outputPrivateBuf`，深度 `outPrivateBufDepth` | 弹出先落私有 buffer，再进共享 output buffer |
| NI 共享 output buffer | 同上 | `m_outputBufDepth`，受设备 credit 与 e-tag 预留槽约束 | 弹出是否成功的关键 |
| RBRG 输出 buffer | `TNetworkInterfaceRbrg.cpp:216-231` | 默认 13 深；对端输入 head 每方向 1 | 跨环背压点 |
| Bridge 待注入/待发设备 buffer | `TBridge.cpp` / `TBridge.h` | 每通道/sub 1 个待注入；每 NI 的 `m_flitToDevice` 默认 1 | 注入等待发生在这里，不在 ring 上 |
| e-tag 预留槽 | `TReserveState.cpp:40-110` | 每个 NI 输出最多 1 个预留槽 | 保证绕环一圈后能弹出 |

因此，“bufferless”不是“整个网络没有 buffer”，而是：**CS 和链路没有可动态排队的 buffer；所有可堆积的 buffer 都在 NI 和设备侧**。CS 的本拍 flit 一定在本周期末离开（弹出或继续前进），不会在 CS 停等。

### 1.2 环上容量与吞吐

对一条 ring、一个 channel、一个 sub-channel：

- 每个 CS 每方向最多处理 1 个 flit/cycle；
- 每个有向链路有 `L` 拍在途管线，最多容纳约 `L` 个 flit；
- 因此一条 ring 每方向的在途容量约为 `CS_NUM + ΣL`，但**没有任何一个位置可以“等”**；
- 一个 CS 每周期最多弹出 1 个 flit（每方向 1 个），最多注入 1 个 flit（每方向 1 个）；若该方向本拍已有过境 flit，则不能注入。

这就解释了为什么路由必须在注入时定死方向：环上没有地方让 flit 停下来重新仲裁方向。

### 1.3 对路由的四个硬约束

1. **方向注入即定**：flit 进入 ring 后只沿 CC 或 CW 一直走，直到从某个目标 CS 弹出；不会在中间 CS 改方向。
2. **弹出失败只能绕环**：目标 CS 的输出 buffer 满、swap 门控、cbusy 等导致弹出失败时，flit 继续同方向前进，绕一整圈后再试。
3. **注入需要“本拍空位”**：只有该 CS 该方向本拍没有过境 flit 时，本地 NI 才能注入；否则本地 flit 留在 NI。
4. **拥塞控制必须是“占位/预留/换向”**：不能靠 CS 队列吸收；只能用 e-tag（弹出预留）、i-tag/leaf-tag/RBRG slot（注入占位替换）、L1/L2 swap（结构换向/绕行）。

## 2. 12top_2bot 与路由相关的拓扑

### 2.1 TOP die（每颗）

| 项 | 值 | 依据 |
| --- | --- | --- |
| ring 数 | 2，且都是 H ring（`ring_cnt 2`、`Hring_cnt 2`） | `parameter_AI_top/ring_cfg/manyring.csv:2-3` |
| CS/ring | 21（FullRing） | `Network_parameter0/1.csv` |
| 设备 | 20 个 AIC port（`0x0-0x13`）+ 16 个 COC port（`0x40-0x4f`） | `manyring.csv` ConnectDev |
| 接入方式 | 每个 AIC 只挂一条 ring（偶数 ring0、奇数 ring1）；COC 成对端口 `0x40/0x41` 分别挂 ring0/ring1 | `manyring.csv:7-54` |
| 跨 ring 连接 | **没有 ConnectPoint**（top `manyring.csv` 中 ConnectPoint 数为 0） | 配置扫描 |
| 端口方向 | 本 export 的 ConnectDev 端口列全部为 `UP` | 配置扫描 |
| 分组 | `portIdGroup 0 0x40 0x41` … `7 0x4e 0x4f` | `manyring.csv:29-36` |

**路由含义**：top die 的 ring0 与 ring1 之间没有 ring 级通路。AIC 的 ring 路由只覆盖**同一条 ring** 上的目标；跨 ring/跨 die 的换环由 COC 设备内部完成（COC 的两个 ring port 属于同一个 `portIdGroup`）。因此：

- `src ring0 → tgt ring1` 的 H-H 路由不会生成，`m_isCanArrived=false`；
- 目标为 COC 组端口时，`mrgSameGrpRte()` 会把同组另一成员的路径合并进来，再由组目标逻辑在**当前 ring 上实际存在**的组端口弹出（见 §4.9、§5.4）。

### 2.2 BOTTOM die（每颗）

| 项 | 值 | 依据 |
| --- | --- | --- |
| ring 数 | 28：H0-11（12 条）+ V12-27（16 条） | `parameter_AI_bottom/ring_cfg/manyring.csv:2-3` |
| CS/die | 840（6×24 + 6×25 + 12×33 + 2×37 + 2×38） | 28 个 `Network_parameter*.csv` 的 `CS_NUM` 求和 |
| 设备 | 96 HA + 96 3DIO + 32 D2D_SLLC + 16 D2U_SLLC + 1 STARS = 241 个本地 port | `manyring.csv` ConnectDev 计数 |
| 8-UP（双 ring） | 193 个：96 HA、96 3DIO、1 STARS；每个 port 在两条 ring 上各 4 个 channel 条目 | ConnectDev 行有 8 组 ring/cs/port |
| 4-UP（单 ring） | 48 个：32 D2D、16 D2U；每个 port 只有 4 个 channel 条目 | ConnectDev 行有 4 组 ring/cs/port |
| NI/die | 193×2 + 48 = 434 | 同上 |
| ConnectPoint | 192 条（96 条 CC 配置 + 96 条 CW 配置），每条对 4 个 channel 都有效 | `manyring.csv:33-235`；`TMultiRing.cpp:236-258` |
| 路由策略 | `routingStrategy1Hop 2`（总路径最短）、`routingStrategy2Hop 0`（1+3 段最短） | `manyring.csv:5-6` |
| 目标扩展 | `aic3dioAllTgtEn 1` | `manyring.csv:12` |
| 分组 | `portIdGroup 0 0x00 0x01` … `15 0x1e 0x1f`（D2D 成对端口） | `manyring.csv:15-30` |

**设备落点规律**（用于理解路由形状，不是硬编码依据）：

- HA 通常挂在两条相邻 V ring 上（例如 `0x200` 在 ring12/13）；
- 3DIO 通常挂在两条 H ring 上（例如 `0x100` 在 ring0/1）；
- D2D/D2U 是单 ring，D2D 的成对端口在同一 V ring 的不同 CS；
- STARS 与 HA 一样是双 V ring。

### 2.3 通道与子通道

`sub_channel_cnt req 1 rsp 2 snp 1 dat 2`（top/bottom `manyring.csv:1`）。每个 channel 是独立的 `TNetwork`，有独立的 CS、Highway 和 NI；**路由表按 channel 分别编译**，不同 channel 的路由可以不同（尤其 2-hop 的设备类型白名单是按 src/tgt port 判断的，同一对 port 在各 channel 的表通常相同，但必须逐 channel 建表）。

### 2.4 与 DAW 的分界

Ring 路由只负责**本 die 内**从源 port 到“本 die 中转 port”的路径。跨 die 的本地中转 port 由 DAW 选择：

```text
设备 flit（tgtid 可能在别的 die）
  → TBridge::initializeRoutingInfo()
  → 若 !isLocalDie(tgtid)：
        tgtIDOnThisDie = DAW::getPaPort(portId, tgtid, paid, srcid, is_dmt, wrrCounter)
  → routeMap[channel][portId][tgtIDOnThisDie]
```

依据：`TBridge.cpp:485-494`、`TBridge.cpp:577-582`。因此外部实现中，**DAW 的 WRR 计数器状态也是路由输入的一部分**：同一 flit 在不同 WRR 相位下可能被分配到不同 D2D/3DIO 端口，从而得到不同的 ring 路由。实现顺序必须与 ESL 一致（按 channel/sub 独立 counter、按注入顺序推进）。

V-ring Detour 也发生在这一层：DAW 先决定是否把 `tgtIDOnThisDie` 改成 detour D2D 端口，并置 `m_isVringDetour=true`；ring 再按 `m_vringDetourIdx` 选 detour 路径。详见 §5.5。

## 3. 路由总体方案

### 3.1 两级结构

```text
                 ┌──────────────────────────────────────────────┐
                 │ 离线：TMultiRing::createRouter()             │
                 │  ring graph → Floyd → 0/1/2-hop/detour/special│
                 │  routeMap[ch][srcPort][localDstPort] = TRouter│
                 └───────────────────────┬──────────────────────┘
                                         │ 只读
设备 flit ──► Bridge：DAW 求 localDstPort ──► 查表得到 TRouter*
                                         │
                                         ▼
                          ┌──────────────────────────────┐
                          │ 注入 NI：选路径/NI，写 flit   │
                          │  routeSelect / routerLevel    │
                          │  tgtCs / tgtAllCs / tgtport   │
                          └──────────────┬───────────────┘
                                         │
              ┌──────────────────────────▼──────────────────────────┐
              │ CS：只做位图判断 + 固定方向 + 尝试弹出               │
              │  命中 tgtCs → 选 UP/DOWN → 弹出；失败则继续绕环      │
              │  未命中 → 沿当前 CC/CW 继续                          │
              └──────────────────────────┬──────────────────────────┘
                                         │ 到达 ConnectPoint 的目标 CS
                                         ▼
                          ┌──────────────────────────────┐
                          │ RBRG NI：routerLevel 前进     │
                          │ 重算下一 ring 的 tgt 位图     │
                          └──────────────┬───────────────┘
                                         │
                                         ▼
                                    下一 ring / 设备
```

### 3.2 关键数据结构

| 结构/字段 | 位置 | 语义 |
| --- | --- | --- |
| `TRouterNode{m_ringId,m_csId,m_port,m_direction}` | `chi_common.h:111-152` | 路径上的一个节点；`m_direction` 是“从该节点离开本 ring 的方向/端口” |
| `TRouter{m_selectId,m_vringDetourIdx,m_isCanArrived,m_priDist,m_secDist,m_routerPath}` | `chi_common.h:160-227` | 一条 (src,dst) 的多路径集合；`m_selectId` 默认路径；`m_vringDetourIdx` detour 专用路径 |
| `TNoCRouterInf{m_localDiePortId,m_routerLevel,m_routeSelect,m_tgtPortId,m_pRoute,m_secSwapFlag,m_onceSecSwapFlag}` | `chi_common.h:254-311` | flit 携带的运行期路由状态 |
| `NetworkFlit::m_tgtCs` | `chi_ring_common.h:278` | 当前 ring 上的**首选目标 CS 位图** |
| `NetworkFlit::m_tgtAllCs` | 同上 | 当前 ring 上所有可接受目标 CS 的并集；首次命中后赋给 `m_tgtCs` |
| `NetworkFlit::m_tgtport` | 同上 | 对应 CS 的目标本地端口是否为 `DOWN`；bit=1 表示 DOWN，0 表示 UP |
| `NetworkFlit::outport_id` | 同上 | 重载字段：在 ring 上为 CC/CW（0/1），在目标 CS 上为 UP/DOWN（2/3） |
| `sender_tagged` / `dest_port_tagged` / `changeRingReserved` / `virtualChannelReserved` / `is_sta_leaf_tagged` / `is_dyn_leaf_tagged` | 同上 | 各类占位/预留标签 |
| `m_isGroupTgt` / `m_groupId` | `TNoCRouterInf` | 目标是一个 `portIdGroup`，不是单个 CS |

> `m_tgtCs`/`m_tgtAllCs` 是 `uint64_t`，因此单 ring CS 数必须 ≤64；`TRingConfig` 在解析 `CS_NUM` 时有 `assert(m_nodeNum <= 64)`（`TRingConfig.cpp:64` 附近）。

### 3.3 一次注入的完整流程

以“设备 flit 进入 Bridge → 进入 ring”为例（同 die 目标；跨 die 只多一步 DAW）：

1. **Bridge 收 flit**：`storeFlitFromOutside()` 从 CHIPort 取 CHI flit，构造 `NetworkFlit`，把 CHI 里的 `flit_router` 拷贝到 `m_nocRouterInfo`（`TBridge.cpp:90-260`）。
2. **首次注入判定**：若 `route.m_pRoute == nullptr`，说明是设备新注入：
   - 同 die：`tgtIDOnThisDie = flit_tgtid`；
   - 跨 die：`tgtIDOnThisDie = DAW::getPaPort(...)`；
   - V-detour：DAW 可能改写 `tgtIDOnThisDie` 并置 detour 标志；
   - `routeMap[channel][m_portId][tgtIDOnThisDie]` 查表，得到 `const TRouter*`；若不可达直接 assert。
3. **绑定默认路径**：`m_routeSelect = m_isVringDetour ? m_pRoute->m_vringDetourIdx : m_pRoute->m_selectId`；`m_routerLevel = 0`；`m_localDiePortId = tgtIDOnThisDie`；`m_tgtPortId = flit_tgtid`（真实最终目标，用于 cbusy/detour）。
4. **选择 NI**（仅 1x2 Bridge）：`pickNiToInsert()` 用路径节点与两个 NI 的 `(ring,cs,port)` 匹配；按 `dualRingRouteFlag`/`dualRingRRFlag`/`adaptRouteFlag` 选 NI，并把 `m_routeSelect` 更新为该 NI 上最短的路径（`TBridge.cpp:622-717`）。
5. **NI 注入**：`TNetworkInterface::pushFlitToIn()`：
   - 普通路径：`shortest_port = path[m_routeSelect][m_routerLevel].m_direction`（level=0，即源节点的出方向）；
   - `m_routerLevel++`（→1）；
   - `m_tgtCs=0, m_tgtAllCs=0, m_tgtport=0`；扫描**所有**路径在 level=1 的节点，凡 `ring == 当前 ring` 就把 CS 并入 `m_tgtAllCs`，`port==DOWN` 则并入 `m_tgtport`；
   - 把选中路径 level=1 的节点 CS 写入 `m_tgtCs`；
   - 执行目标扩展（group/AIC-3DIO/D2U/multicast）；
   - 选择输入 buffer 方向（12top `shareBufferEn=true`，按 `outport_id % 2` 放入对应 share 队列）。
   依据：`TNetworkInterface.cpp:414-655`。
6. **NI 内部**：`pre_work()` 把 share → head；`candidateArb()` 选方向；`tryLocalToWay()` 把 head flit 放进 CS 的本拍 `m_sendFlit`（若该方向本拍为空）。
7. **环上**：CS 按位图判断是否目标；目标则尝试弹出到 NI，非目标则继续；`xfer_phase()` 把本拍 flit 发往同方向邻居的 `m_highWayBuf`。

### 3.4 环上执行语义

每个 CS、每个方向、每个周期：

```text
flit = 从该方向链路管线取出的本拍 flit（ready_time <= now），可能为空

if flit 非空:
    if flit 是 group 目标 and 本 CS 有匹配 group 的本地 NI:
        outport = 该 NI 的本地端口；尝试弹出
    else if flit.m_tgtCs 的 bit[本 CS] == 1:
        if 本 CS 出现在其他候选路径的同一 level 节点:
            选 priDist 最小的那条路径，更新 m_routeSelect
        outport = m_tgtport bit[本 CS] ? DOWN : UP
        m_tgtCs = m_tgtAllCs          # 首次命中后放开所有等价目标
        尝试弹出；失败则本拍 flit 继续保留，等待 xfer 发走
    else:
        outport 保持当前 CC/CW 方向

if flit 为空 且 本地 NI 有候选:
    把本地候选装入 m_sendFlit（受 tag/swap/流控门控）

xfer: 把 m_sendFlit 发往同方向邻居（除非已被弹出）
```

依据：`TCsHighWay.cpp:235-288`（仲裁顺序）、`:355-693`（弹出）、`:695-820`（注入）、`:1314-1351`（目标判断）、`:1037-1077`（xfer）。

几个容易实现错的点：

- **`m_tgtCs` 不是“所有目标”**：它是当前选中路径的首选目标；`m_tgtAllCs` 才是所有等价目标。只有 `isTgtCs()` 命中并把 `m_tgtCs = m_tgtAllCs` 之后，flit 才能从其他等价 CS 弹出。
- **`m_tgtport` 是并集**：它按所有路径在该 level 的 `port` 逐位或；因此某个 CS 的 UP/DOWN 选择可能来自另一条候选路径。
- **路径重选只发生在位图命中的 CS 上**：`isTgtCs()` 本身对每个本拍 flit 都会调用（group 分支不受位图限制），但位图分支只在本 CS 属于 `m_tgtCs` 时命中；不会在路过一个“非首选但属于 all”的 CS 时提前重选/弹出。
- **方向不重算**：普通 flit 在环上不会因为“当前 CS 到目标更近”而翻转方向；方向是注入时 `path[0].m_direction` 决定的。
- **CS 不停留**：弹出失败不是“留在 CS 等下一拍”，而是本拍继续发往下一 CS；所谓“下一圈再试”是绕完整条 ring 后再次经过该 CS。

### 3.5 跨环执行语义（RBRG / ConnectPoint）

`ConnectPoint` 在两侧 CS 上各创建一个 `TNetworkInterfaceRbrg`，两个 NI 直接互指，不经过 `TBridge`（`TMultiRing.cpp:622-651`）。跨环时：

1. flit 在源 ring 的目标 CS 上按位图命中，`outport` 指向 RBRG NI（`UP`），弹出到 RBRG 输出 buffer；
2. `TNetworkInterfaceRbrg::pushFlitToOutBuffer()`：
   - `m_routerLevel++`（例如 1 → 2）；
   - 若 `m_secSwapFlag || m_onceSecSwapFlag`：调用 `getThisRingTgt()` 按“下一 ring + 当前 CS + 目标 port”动态重算方向和目标；
   - 否则：`dir = path[m_routeSelect][m_routerLevel].m_direction`；
   - 断言 `path[m_routerLevel]` 的 `(ring,cs)` 等于对端 NI 的 `(next_ring,next_cs)`；
   - `m_routerLevel++`（2 → 3），收集 `path[m_routerLevel]` 中属于下一 ring 的 CS，写入 `m_tgtAllCs/m_tgtport`，选中路径的 CS 写入 `m_tgtCs`；
   - 清空并重算 `m_tgtCs/m_tgtAllCs/m_tgtport`，写入输出 buffer。
   依据：`TNetworkInterfaceRbrg.cpp:233-311`。
3. `xfer()`：对端 input credit >0 时，把 flit 从输出 buffer 取出，`reInitializeNetworkFlit()` 保留路由状态、重置其它字段，推入对端 NI 的输入 head（`TNetworkInterfaceRbrg.cpp:144-195`）。
4. 对端 ring 的 CS 在下一拍看到该 flit 的 head，按新 ring 的方向/位图继续。

**`routerLevel` 的取值规律**（对一条 0/1/2-hop 路径）：

| 路径形状 | 路径节点数 | 注入后 level | 第一次换环后 | 第二次换环后 |
| --- | --- | --- | --- | --- |
| 0-hop 同 ring | 2 | 1（目标节点） | — | — |
| 1-hop H↔V | 4 | 1（conSrc） | 3（目标节点） | — |
| 2-hop V→H→V | 6 | 1（con1v） | 3（con2h） | 5（目标节点） |

也就是说：**ring 上正在使用的 level 总是奇数**（1/3/5），偶数 level 是“换环入口节点”，只在 RBRG 内部短暂使用。

**跨环的关键约束**：

- RBRG 的输出 buffer 默认 13 深，对端输入 head 每方向 1 个；对端 credit 不足时 flit 留在输出 buffer，不会丢。
- `rbrgOneFlitPerCycle=false` 时，每个方向每拍最多转发 1 个；两个方向独立。
- 12top 的 `reservedChangeRingSlot=false`，所以 RBRG 没有预留 slot；跨环注入和普通本地注入一样，要等该 ring 的 CS 本拍该方向为空。
- 12top bottom 有 96 条 CC + 96 条 CW ConnectPoint；top 没有 ConnectPoint。

### 3.6 弹出到设备

目的地是设备时，flit 在目标 CS 上弹出到对应的设备 NI：

1. `isTgtCs()` 设置 `outport = UP/DOWN`（或 group NI）；
2. `tryWayToLocal()` 检查：
   - swap 门控；
   - `canSendFlitToLocal()`：目标 NI 的私有输出 buffer 未满，且共享 output buffer 的可用 credit ≥ 预留槽数；
   - 概率拒绝（仅配置了 `probRejectEn` 的 3DIO RSP）；
3. 成功：flit 进入目标 NI 的私有输出 buffer，`ready_time = now + outLatency - 1`；`outputBufferFlow()` 在后续周期把它移入共享 output buffer；设备侧按 credit 取走；NI 的 `pushFlitToOutBuffer()` 会再 `m_routerLevel++`（到达路径末尾，之后不再使用）。
4. 失败：`eject_failed_times++`，e-tag 尝试预留；flit 本拍继续沿 ring 前进。

依据：`TCsHighWay.cpp:355-693`、`TNetworkInterfaceBase.cpp:619-660`、`TNetworkInterface.cpp:667-682`。

### 3.7 方向与端口编码

| 常量 | 值 | 用途 |
| --- | --- | --- |
| `CC_DIRECTION` | 0 | ring 逆时针（具体几何方向由配置决定，代码只认 0/1） |
| `CW_DIRECTION` | 1 | ring 顺时针 |
| `UP_PORT` | 2 | 本地 NI 0；在路径节点中表示“从该 CS 的 UP 侧离开” |
| `DOWN_PORT` | 3 | 本地 NI 1 |
| `isLocalPort(p)` | `p==2 || p==3` | 判断 `outport_id` 是“本地端口”还是“环方向” |
| `isSameDirection(flitOut, dir)` | 本地端口视为 `m_circleDirection` | 直接连接/swap 时判断 flit 是否与当前方向一致 |

`m_circleDirection` 在 FullRing 下按 CS 位置奇偶交替（`position % 2`，`TRingConfig.cpp:505-509`）；它只影响“flit 的 outport 是本地端口时，是否与某个环方向视为一致”，不影响普通路径的 `m_direction`。

## 4. 路由表编译（外部实现的核心）

### 4.1 输入

| 文件 | 用途 |
| --- | --- |
| `ring_cfg/manyring.csv` | `ring_cnt/Hring_cnt/sub_channel_cnt`、`ConnectDev`、`ConnectPoint`、`portIdGroup`、`SpecialRoute`、`routingStrategy1Hop/2Hop`、`aic3dioAllTgtEn` |
| `ring_cfg/Network_parameter{i}.csv` | 每 ring 的 `CS_NUM`、`Node_list`、`Topology`、`Link`（物理延迟 + 路由权重） |
| `ring_cfg/Network_parameter_common.csv` | `etagReserveCycle`、`reservedChangeRingSlot`、`inoutStat*` 等 |
| `ring_cfg/port_*.toml` | NI buffer/延迟/swap/routing 覆盖 |
| `parameter_AI_bottom/daw.cfg` | 跨 die 本地中转端口、V-detour 开关/权重/PG list |

### 4.2 单环方向表：权重图与物理延迟必须分开

`Network_parameter{i}.csv` 的 `Link` 行有两种数值：

```text
Link (CS a p) (CS b q) <physical_latency> [<route_weight>]
```

`TRingConfig.cpp:139-180` 的解析规则：

- **物理延迟** = 第一个数（`latency`），写入 `m_linkLatencyList[cs][port]`，用于真实时序；
- **路由权重** = 如果行尾还有第二个数（9 个 token），写入 `m_topologyGraphList`，用于 Floyd 最短路径、方向表和 `m_priDist`；
- 如果没有第二个数，权重 = 物理延迟。

12top 的例子（注意两者不同）：

| 配置 | 物理延迟 | 路由权重 |
| --- | --- | --- |
| top `Network_parameter0.csv` 第一条 `Link ... 2 1` | 2 | 1 |
| bottom `Network_parameter12.csv` 第一条 `Link ... 5 10` | 5 | 10 |

**外部实现必须建两张图**：

```text
latency_graph[cs][dir]  = physical_latency   # 决定 flit 真正几拍到达
weight_graph[cs][dir]   = route_weight       # 决定 Floyd 最短路、方向表、路径 priDist
```

如果把两者混用，会出现“路由方向选对了但延迟全错”或“路径最短但方向和 ESL 不一致”的问题。

单环方向表生成：

1. 对 `weight_graph` 跑 Floyd（`FloyedShortestPath`，`common.h:89-119`）：
   - 只在新距离 **严格小于** 时更新 `NextNode`，因此等长路径保留先遍历到的下一跳；
   - 循环 `k` 从 0 到 N-1，等长时先出现的中间节点获胜；
   - 这个 tie-break 是确定性的，外部实现必须用同样的循环顺序和 `<` 条件。
2. 对每个 `(srcCs, dstCs)`：
   - `next = NextNode[src][dst]`；
   - `direction = neighboringPortMap[src][next]`（相邻链路配置的端口号，0=CC 出，1=CW 出）；
   - 若 `src == dst`：`direction = circleDirection(src) = position(src) % 2`（FullRing）。
3. 若 `Network_parameter{i}.csv` 有 `Special_Routing`，用其覆盖对应 `(src,dst)` 的方向。
4. `m_shortestLatencyList[src][dst]` 是 **weight** 和，不是物理延迟和；它既用于 `m_priDist`，也用于 `getThisRingTgt()` 的“最近目标”选择。

### 4.3 Ring 级图

对每个 channel：

```text
ringGraph[i][i] = 1
ringGraph[i][j] = 2   if 存在 i↔j 的 ConnectPoint
ringGraph[i][j] = INT_MAX otherwise
```

跑 `MultiFloyedShortestPath()`（`common.h:121-157`）得到：

- `m_ringDist[ch][src][dst]`：ring 间跳数（自身 0、直连 1、两跳 2 …，注意图里 diag=1，所以实际存的是“1+跳数”）；
- `m_ringToRingNextRing[ch][src][dst]`：所有等长最短路径的下一 ring 列表。

这两个结果是 `getThisRingTgt()` 选择**下一环**的依据，和静态 1-hop/2-hop 的权重选路不是同一套度量：静态路径用权重枚举/选优；动态重算先用 ring 跳数选下一环，再用 `m_shortestLatencyList`（权重）选本环方向和目标 CS。

### 4.4 0-hop（同 ring）

`generate0HopRouter()`（`TMultiRing.cpp:789-815`）：

```text
path = [srcNode, tgtNode]
srcNode.direction = (srcCs == tgtCs) ? tgtNode.port : dirTable[srcCs][tgtCs]
priDist = shortestLatency[srcCs][tgtCs]     # weight
secDist = 0xffff
```

`m_selectId` 取 priDist 最小；相同 priDist 时保留先加入的路径（严格 `<`）。

### 4.5 1-hop（H↔V）

`generate1HopRouter()`（`TMultiRing.cpp:817-911`）：

```text
for each ConnectPoint con between srcRing and tgtRing:
    conSrc = con 在 srcRing 的节点
    conDst = con 在 tgtRing 的节点
    path = [srcNode, conSrc, conDst, tgtNode]
    srcNode.direction   = srcCs==conSrc.cs ? conSrc.port : dirTable_src[srcCs][conSrc.cs]
    conDst.direction    = conDst.cs==tgtCs ? tgtNode.port : dirTable_dst[conDst.cs][tgtCs]
    pri/sec 按 routingStrategy1Hop
```

`routingStrategy1Hop`（bottom 用 2）：

| 值 | pri | sec |
| --- | --- | --- |
| 0 | srcRing 段（src→conSrc） | dstRing 段（conDst→tgt） |
| 1 | dstRing 段 | srcRing 段 |
| 2 | 两段之和 | 0xffff |
| 3 | H ring 上那一段 | 另一段 |
| 4 | V ring 上那一段 | 另一段 |

选优：`pri` 小者优先；`pri` 相同看 `sec`；都相同保留先加入的路径（`TMultiRing.cpp:902-905`）。

**注意**：1-hop 不做设备类型白名单。只要存在 ConnectPoint，H 侧任何设备到 V 侧任何设备都可以生成路径。

### 4.6 2-hop（V→H→V）

`generate2HopRouter()`（`TMultiRing.cpp:913-1102`）：

**第一步：设备类型白名单**。只有以下无序对允许生成 2-hop 路径：

| # | 设备对 |
| --- | --- |
| 1 | 3DIO ↔ HA |
| 2 | 3DIO ↔ SLLC_D2D |
| 3 | 3DIO ↔ SLLC_D2U |
| 4 | HA ↔ SLLC_D2D |
| 5 | HA ↔ SLLC_D2U |
| 6 | SLLC_D2D ↔ SLLC_D2U |
| 7 | STARS/SDMAM ↔ HA |
| 8 | STARS/SDMAM ↔ SLLC_D2D |
| 9 | STARS/SDMAM ↔ SLLC_D2U |

依据：`TMultiRing.cpp:931-981`。**没有 HA↔HA、3DIO↔3DIO、D2D↔D2D、STARS↔STARS 的 2-hop 路径**。这不是遗漏，外部实现不要自行补全；这些组合在不同 V ring 上应保持 `m_isCanArrived=false`。

**第二步：H ring 映射**。先尝试把路径固定到某条 H ring：

- 若 src 或 tgt 是 HA：
  ```text
  ha_idx = ((ha_port_id & 0xffff) - 0x200) % 6
  group0 = {11, 8, 7, 4, 3, 0}
  group1 = {10, 9, 6, 5, 2, 1}
  vring = (src 是 HA) ? srcRing : tgtRing
  if ((vring < 20 && vring % 2 == 0) || (vring >= 20 && vring % 2 == 1))
      mapped = group0[ha_idx]
  else
      mapped = group1[ha_idx]
  ```
  依据：`TMultiRing.cpp:986-1006`。若 src 和 tgt 都是 HA，代码优先用 src 的 HA id 和 src ring；但 HA↔HA 本身不在白名单，不会走到这里。
- 否则若 src 或 tgt 是 STARS/SDMAM：
  ```text
  mapped = 8 + (src 是 STARS/SDMAM ? srcRing : tgtRing) % 2
  ```
  依据：`TMultiRing.cpp:1008-1012`。
- 否则 `mapped = UINT32_MAX`，扫描所有同时连接两条 V ring 的 H ring。

**第三步：枚举 ConnectPoint 组合**：

```text
for hring in 0..Hring_cnt-1:
    if hring 不连接 srcRing 或 不连接 tgtRing: continue
    if mapped != UINT32_MAX && hring != mapped: continue
    for con1 in ConnectPoints(srcRing → hring):
        con1v = con1 在 srcRing 的节点
        con1h = con1 在 hring 的节点
        for con2 in ConnectPoints(hring → tgtRing):
            con2h = con2 在 hring 的节点
            con2v = con2 在 tgtRing 的节点
            path = [src, con1v, con1h, con2h, con2v, tgt]
            # 方向同 1-hop，逐段用各自 ring 的 dirTable
            pri/sec 按 routingStrategy2Hop
```

`routingStrategy2Hop`（bottom 用 0）：

| 值 | pri | sec |
| --- | --- | --- |
| 0 | src→con1v 段 + con2v→tgt 段（1+3 段） | con1h→con2h 段（2 段） |
| 1 | 三段总长 | 0xffff |

选优规则同 1-hop：严格 `<`，先加入者优先。

### 4.7 V-ring Detour

`generateVringDetourRouter()`（`TMultiRing.cpp:1104-1270`）只对 V→V、且满足以下条件的组合生成：

- 两条 V ring 属于同一 `vring_group`：
  ```text
  vring_group_map = {0,1,0,1,2,3,2,3, 4,5,4,5,6,7,6,7}  # V12..V27
  ```
- 设备对是 **HA↔SLLC_D2D** 或 **3DIO↔SLLC_D2D**。

路径选择：

- 前向（tgt 是 D2D）：从 src 侧选最近的 ConnectPoint 上 H ring，H ring 固定为 `11`（V ring 为 <20 偶数或 ≥20 奇数）或 `10`（其余），再选到 tgt 侧最近的 ConnectPoint；
- 后向（src 是 D2D）：沿 V ring 按固定方向走到**第一个**能上 mapped H ring 的 RBRG；`srcRing < 20` 时向 CW 走，否则向 CC 走；然后再选 H ring 上到 tgt 侧的最短 ConnectPoint。

`m_vringDetourIdx` 记录该路径；`m_priDist` 只取最后一段 `con2v→tgt` 的距离（不是全路径总长），这是代码现状，外部实现照抄即可。运行时是否走 detour 由 DAW 决定，见 §5.5。

### 4.8 SpecialRoute / SpecialPRBSRoute

`manyring.csv` 中的 `SpecialRoute` / `SpecialPRBSRoute` 直接给出 `TRouter`，在 `createRouter()` 末尾覆盖 `m_routerMap`，并把 `m_selectId=0`（`TMultiRing.cpp:653-662`）。12top 的 top/bottom `manyring.csv` 中这两类行数量均为 0，因此本 export 不需要实现 PRBS；但外部配置加载器应保留解析能力，遇到时按“覆盖 + 固定 selectId=0”处理。

### 4.9 portIdGroup 合并

`mrgSameGrpRte()`（`TMultiRing.cpp:576-631`）在 `createRouter()` 中、`SpecialRoute` 覆盖之前执行：

```text
for channel:
  for src not in any group:
    for group:
      for tgtId in group:
        NewRouter[src][tgtId] = old[src][tgtId]
        for each sameTgtId in group (≠ tgtId):
            if old[src][sameTgtId].m_isCanArrived:
                if 目标 router 不可达: 整体拷贝该 router
                else: 把该 router 的所有 path/pri/sec 追加到目标 router
```

效果：

- **让组内不可达成员变得可达**：典型是 top 的 `0x41`（ring1）从 ring0 的 AIC 看本来 H-H 不可达；合并 `0x40`（ring0）的路径后，`0x41` 这条表项也可用了。运行时靠 group 目标逻辑在 ring0 的 `0x40` NI 上弹出，再由 COC 内部送到 `0x41`。
- **不重算 `m_selectId`**：如果原表项可达，保留自己的 `m_selectId`，只追加路径；如果原表项不可达，整体拷贝同组 router（包括 `m_selectId`）。
- 合并后的路径可能起点在另一条 ring；`pickNiToInsert()` 会按 NI 匹配重新选 `m_routeSelect`，单 NI 情况下要额外校验 `path[m_routeSelect][0].ring == NI ring`。

### 4.10 selectId 与 tie-break

- 所有生成函数都用**严格小于**更新 `m_selectId`：`pri` 更小，或 `pri` 相等且 `sec` 更小；完全相等时保留先加入的路径。
- 先加入顺序由循环顺序决定：0-hop 是 src/tgt attachment 双重循环；1-hop 是 ConnectPoint 列表顺序；2-hop 是 H ring → con1 → con2 的顺序。
- `SpecialRoute` 覆盖后 `m_selectId=0`；`mrgSameGrpRte()` 追加路径不改变 `m_selectId`。
- `isTgtCs()` 的运行时重选也用严格小于：在当前 CS 匹配的路径中取 `m_priDist` 最小；相同则保留先遍历到的路径（路径下标小者）。

### 4.11 目标位图的生成

在注入（`pushFlitToIn`）和 RBRG 输出（`pushFlitToOutBuffer`）时：

```text
for each path p in route.m_routerPath:
    if p[level].ring == 当前 ring:
        set bit p[level].cs in tgtAllCs
        if p[level].port == DOWN: set bit in tgtport
tgtCs = bit( path[routeSelect][level].cs )
```

注意：

- `tgtAllCs` 是**所有路径**在当前 ring 同一 level 的并集，可能包含来自不同起点的等价出口；
- `tgtCs` 只来自当前 `routeSelect`；
- `tgtport` 是并集，不是选中路径的端口；
- 若当前 ring 上没有任何路径节点，`tgtCs` 会是 0，代码 assert；外部实现应在编译期保证每个 level 至少有一个节点落在当前 ring。

### 4.12 12top 路由形状示例

> 以下只表示路径结构和方向来源，不给出具体权重数值；具体 `m_selectId` 由配置权重决定。

| 场景 | 路径结构 | 关键点 |
| --- | --- | --- |
| top AIC `0x0` → COC 组 `0x41` | 组内不可达 → 合并 `0x40` 的 0-hop 路径：`[ring0 CS0, ring0 CS1]` | 在 ring0 CS1 的 group NI（`0x40`）弹出；不会去 ring1 |
| bottom 3DIO `0x100` → HA `0x200` | 1-hop：`[ring0/1 CS24, conSrc, conDst(V12/V13), CS5]` | 两条以上 ConnectPoint；strategy2 选总权重最短 |
| bottom HA `0x200` → D2D `0x04` | 2-hop：`[V12 CS5, con1v, con1h(H11), con2h, con2v(V14), CS0]` | HA idx=0、V12 偶数 → H11 |
| bottom HA `0x200` → D2D `0x00` | 0-hop：`[V12 CS5, V12 CS0]` | 同 V ring，不需要 2-hop |
| bottom D2D `0x00` → 3DIO `0x100` | 1-hop：`[V12 CS0, conSrc, conDst(H0/H1), CS24]` | strategy2 选总权重最短 |
| bottom HA `0x200` → HA `0x20c` | **不可达** | HA↔HA 不在 2-hop 白名单；不要补路 |
| bottom 3DIO `0x100` → 3DIO `0x110` | **不可达**（不同 H ring） | H-H 无 2-hop 生成；若实际流量存在，需检查上层绑定 |

## 5. 运行期路由选择

### 5.1 Bridge 入口与 DAW

见 §2.4。要点：

- 同 die 目标直接用 `tgtid` 查表；
- 跨 die 目标先由 DAW 求 `tgtIDOnThisDie`，再查表；
- `m_tgtPortId` 保存真实最终目标（用于 cbusy/detour），`m_localDiePortId` 保存本 die 中转 port（用于路由表 key 和 `getThisRingTgt`）；
- DAW 的 WRR 计数器按 `channel × sub` 独立；外部实现不能在多个 sub-channel 间共享计数，否则路由分布会偏。

### 5.2 1x2 Bridge 的 NI 选择

`pickNiToInsert()`（`TBridge.cpp:622-717`）：

1. 对每个 NI，检查 `m_routerPath` 中 level 位置的节点是否与 `(ni.ring, ni.cs, ni.port)` 匹配；
2. `pathCnt==1`：选该 NI；若 `adaptRouteFlag` 且该 NI credit 不足，切到另一个 NI（de-routing，可能绕远）；
3. `pathCnt==2`：
   - `dualRingRouteFlag`：首选 NI credit ≤ `dualRingLowCrd` 且另一 NI credit ≥ `dualRingHighCrd` 时切换；
   - `dualRingRRFlag`：两条路径等长时，按 `m_selectNiRRList[ch][sub]` 轮转；
4. 选定 NI 后，在该 NI 匹配的路径中取 `m_priDist` 最小者，更新 `m_routeSelect`。

12top：`dualRingRRFlag` 出现在 HA、3DIO、SLLC_D2U 的 toml；没有 `dualRingRouteFlag`/`adaptRouteFlag`。因此双 ring 设备主要是**等长 RR**，不是 credit 自适应。

### 5.3 方向覆盖机制（只改方向，不改目标）

这些机制在 `pushFlitToIn()` 中覆盖 `outport_id`，但 `m_tgtCs/m_tgtAllCs` 仍按原路径计算；因此 flit 可能“反方向绕远路”到同一个目标：

| 机制 | 配置/位置 | 行为 | 12top |
| --- | --- | --- | --- |
| `ratioRouting` | `port_*.toml [[channel.ratioRouting]]`，`TNetworkInterface.cpp:446-498` | 按 srcid/tgtid 匹配，WRR 在“最短方向”和“反向”之间分流 | 未配置 |
| HA special | `ha_special_routing=true`，`TNetworkInterface.cpp:465-507` | 发往 D2D SLLC 的 HA 流量，3 态 RR：1/3 反向、2/3 最短 | 8 个 HA port（RSP） |
| SLLC special | `sllc_special_routing=true`，`TNetworkInterface.cpp:471-516` | 发往远端 HA（0x205/0x211/…）的 SLLC 流量，3 态 RR | D2D 的 REQ/SNP/DAT |
| `ubDynRouting` | `TNetworkInterface.cpp:483-520` | 注入失败超阈值后翻转方向 | 未配置 |
| `adaptRouteFlag` | 1x2 Bridge + NI | credit 阈值切换方向/NI | 未配置 |
| L1 swap | `TPortConfig l1Swap*` | swap 态强制 NI 方向（可能覆盖路径方向） | ChangeRing/SLLC 开启 |

### 5.4 目标扩展

| 机制 | 触发 | 效果 | 12top |
| --- | --- | --- | --- |
| `portIdGroup` | 目标 port 属于 group | `m_isGroupTgt=true`；每个 CS 先检查组内 NI；`getThisRingTgt()` 会把同组所有 CS 并入目标 | top COC 8 组；bottom D2D 16 组 |
| `aic3dioAllTgtEn` | bottom、非 DAT、真实 tgt 是 AIC、本 die 中转是 3DIO、当前 ring 是该 3DIO 的 ring | 把该 ring 上所有连到 AIC 所在 top die 的 3DIO CS 并入 `m_tgtCs/m_tgtAllCs`（`TNetworkInterface.cpp:588-601`） | 开启（`manyring.csv:12`） |
| `d2uSllcAllTgtEn` | IO die、本地中转是 D2U | 把本 ring 所有 D2U CS 并入目标 | 12top IO die 未实例化 |
| multicast | `m_isMultiCast` | `getThisRingTgtForMultiCast()` 合并多个目标；在目标 CS 分裂/清除已投递目标 | af01 默认不依赖；第一版可不实现 |
| DMT broadcast | `m_isDmtBroadCast` | 两个目标 ID/txn；在 RBRG 或 CS 分裂；`dmt_swap_tgt01_optimization` 可交换顺序 | 可选 |

### 5.5 V-ring Detour 运行时

前置条件（`TBridge.cpp:495-548`）：

1. 目标本地中转 port 是 `SLLC_D2D`；
2. `DAW::isChannelDetourEn(channel)` 为 true（12top `d2d_sllc_detour_en true true true true`，4 个 channel 全开）；
3. `DAW::isD2DSllcNeedDetour(original_sllc_idx, forward=true)`：当前 SLLC 所在 V ring 在 PG list 中，而同组另一条 V ring 不在；
4. `DAW::isPartitionNeedDetour(src_partition, d2d_partition)`：按 partition 等价/镜像关系决定；
5. 对 HA→HA / HA→Top / 3DIO→… 按 `daw.cfg` 的 `d2d_sllc_detour_*_ratio` 做 WRR（keep : detour）。

满足后：

- `tgtIDOnThisDie` 改为 detour D2D 端口；
- 对应 CHI flit 的 `m_isVringDetour=true`；
- `TBridge` 注入时 `m_routeSelect = m_pRoute->m_vringDetourIdx`。

后向（src 是 D2D、目标是 AIC）：若 `m_isVringDetour` 且 tgt 是 AIC，DAW 用 `getVringDetour3DioPortId()` 选相邻 V ring 的 3DIO，再从该 3DIO 回 top die（`TBridge.cpp:554-575`）。

**外部实现要点**：detour 的 WRR 是“keep : detour”权重，不是简单概率；初始相位来自 `std::hash` 种子。要和 ESL 对齐，必须使用相同的 arbiter 初始相位或导出 ESL 的相位。

### 5.6 DMT / multicast（第一版可裁剪）

- multicast 的目标是 `std::vector<std::vector<uint32_t>>`，每个 group 内多个 port；`getThisRingTgtForMultiCast()` 合并目标 CS，flit 在目标 CS 弹出时分裂并清除已投递目标。
- DMT 有两个目标（本 die + 另一目标），可在 RBRG 处分裂；`dmt_split_at_ringBridge_optimization` 控制是否在 RBRG 分裂。
- 12top af01 基线不依赖多播/DMT；第一版外部实现可先只保留字段和单播路径，遇到多播时明确报“未实现”，不要静默按单播处理。

### 5.7 哪些事情不在每个 CS 做

- 不查 `routeMap`；
- 不比较“当前 CS 到目标的距离”；
- 不改变 CC/CW 方向；
- 不重新选择路径（除非当前 CS 命中 `m_tgtCs` 且存在同 CS 的候选路径）；
- 不做跨环（跨环只发生在 RBRG NI）。

## 6. Bufferless 下的拥塞、重试与标签

### 6.1 弹出成功/失败

`tryWayToLocal()` 的准入条件（按顺序）：

1. swap 门控：L1 swap 态要求“一上一下”或方向匹配；非 swap 态若输出槽低于 `l1SwapOutBufferThLow` 会阻止非配对弹出；
2. `canSendFlitToLocal()`：
   - `tgtNI->canOutput(direction)`：私有输出 buffer 未满，且共享 output buffer 可用 credit ≥ 已预留槽数；
   - 若失败且 flit 未打 e-tag：`reserveState->tryToTag(direction, now)` 打标；
   - 若 flit 已在本 CS 打过 e-tag 且 `checkSlotReserved()` 为真：清除预留位并允许弹出（即使当前 `canOutput` 本来会失败，预留槽保证了空间）。
3. `probRejectEn`：只对目标设备是 AIC 的 flit，按 `probRejectRatio:probAcceptRatio` WRR 随机拒绝（24 个 3DIO RSP port 配置了 `2:3`）。

失败时：

- `eject_failed_times++`；
- 输出失败计数/窗口计数累加（用于 cbusy/L2 swap）；
- flit 不在 CS 停留，本拍继续沿原方向前进。

依据：`TCsHighWay.cpp:355-454`、`TNetworkInterfaceBase.cpp:653-660`。

### 6.2 e-tag（弹出预留）

`TReserveState`（`TReserveState.cpp`）每个 NI 输出方向最多 1 个预留槽：

- 弹出失败时 `tryToTag(inputDir, now)`：同一方向只打一次，记录 `m_tagTime`；
- 每当 NI 输出 buffer 弹出一个 flit，`grantReserveSlot(now)` 检查：
  ```text
  reservCycle = tagTime + oneCycleLatency - now
  if (已打标 && 未预留 && reservCycle <= etagReserveCycle)
      预留 1 个槽，m_reservedSlots++
  ```
- 被 tagged flit 绕环回来时，`checkSlotReserved()` 为真 → 清除预留并允许弹出；
- 超时清理：`tagTime + oneCycleLatency + 3 < now` 时清除 tag/预留（`tryClearEtag()`）。

12top：top `Network_parameter_common.csv` 配了 `etagReserveCycle 10`；bottom common **没有配这一项**，`TRingConfig` 也没有默认赋值（`reset()` 未初始化该字段）。外部实现建议：有配置则用配置；没有配置时按 0 处理并在日志中标记“bottom etagReserveCycle 未配置，需与 ESL 实测校准”。这是一个已知的配置缺口，不要臆造一个“合理值”。

### 6.3 i-tag（注入优先/占位替换）

`tryLocalToWay()` 失败时，若满足：

- 本地候选尚未 `sent_tag`；
- CS 上没有已存在的 i-tag（`m_haveItag==false`）；
- `candidate->checked_time + 2*itagThreshold <= now`（12top `itagThreshold=64`，即约 128 拍注入失败后触发）；

则把当前占用该方向的过路 flit 标记为 `sender_tagged`，记录 `tagger_sender_ID{cs,port}` 和 `sender_tagger_OutputPort`，`m_canCancel=false`；本地候选 `sent_tag=true`。

后续 `tryItagProcess()`：

- 只有当占用 flit **已经变成 invalid 占位**（`valid==false`）且 tag 属于本 CS/本方向时，才用本地候选替换它；
- 若本地候选已不在，按 `m_canCancel` 决定是否删除占位/清 tag；
- `isHighwayItag()` 在 `candidateArb()` 中给该 NI 的候选更高优先级。

外部实现建议：第一版先实现“空位注入 + e-tag”，i-tag 作为 P2 的公平性补充；因为 i-tag 只在长时间注入失败（>128 拍）时触发，对 af01 平均延迟影响小于 e-tag，但对尾延迟和公平性有影响。

### 6.4 leaf-tag / RBRG 预留 slot

- **静态 leaf-tag**：在指定 CS 的指定方向放入 `is_sta_leaf_tagged=true` 的 invalid 占位；`tryLeafTagProcess()` 允许特定设备（如 COC）替换它。
- **动态 leaf-tag**：`updateLeafTagStatus()` 按注入失败率窗口调整占位数量；`tryLeafTagProcess()` 同样只替换 invalid 占位。
- **RBRG slot**：`reservedChangeRingSlot=true` 时在 CS 上放 `changeRingReserved=true` 的 invalid 占位，`tryRbrgSlotProcess()` 按设备类型/目标 ring 允许替换。

12top：

- `reservedChangeRingSlot false`（top/bottom `Network_parameter_common.csv`），所以没有 RBRG 预留 slot；
- `fc_config.csv` 没有开 `dyn_leaf_tag_en`，也没有静态 leaf-tag 配置；所以 leaf-tag 关闭。

外部实现可以先把这些路径留成可选模块；不要默认开启，否则会改变环上的占位数量和注入机会。

### 6.5 注入仲裁

`candidateArb()`（`TNetworkInterfaceBase.cpp:305-437`）在两个输入 head 之间选一个方向：

1. 只有一个 head 有 flit：选它；若 `inputHighwayRedirectEn` 且该方向 highway 不空、另一方向空，则改投另一方向；
2. i-tag 优先；
3. L1 swap 态：按 `m_l1SwapCurrDirection`，buffer 方向按 `m_l1SwapDirectionRR` 每 2 个成功翻转；
4. 哪边 highway 空选哪边；
5. 输入 buffer 占用多的一边优先（含 `busyDirection` 阈值）；
6. 都相同：选上次方向的反方向（公平）。

`tryLocalToWay()`（`TCsHighWay.cpp:695-820`）：

- 每个方向独立扫描本地 NI；起点是 `m_localInputTokenList[dir]`，循环从 `(token+1)%2` 开始，胜者更新 token；
- 每个方向每拍最多注入 1 个；
- 若 `canInsertAfterRemove=true`（12top 全部 NI 都是），`work_phase` 先执行两个方向的 `tryWayToLocal()`（弹出），再执行 `tryLocalToWay()`（注入）；否则顺序相反。
- 若 CS 配置 `directConnect`（12top 未配置），本地到本地的 flit 可以不经过 highway，直接从一个 NI 的 head 推到另一个 NI 的输出 buffer。

**外部实现必须保留“先弹后注”**：弹出成功清空本拍方向后，同一拍本地注入才能使用该空位；否则每个弹出都要多等一拍，吞吐和延迟都会偏。

### 6.6 L1 / L2 swap 对路由的影响

完整状态机见 `DV200_RING_SWAP_MECHANISM.md`；这里只列与路由相关的部分：

- **L1 swap（NI 级）**：当输出槽低于阈值时，NI 进入 swap 态；弹出和注入必须“一上一下”同拍配对，且方向按 `l1SwapCurrDirection` 固定。对路由的影响是：注入方向可能被强制为 swap 方向，即使路径方向是另一个；`sendFlitToWay()` 会记录 `isSameDirection` 不一致的次数。
- **L2 swap（ring 级）**：NI 连续约 512 拍注入失败/输出失败后进入 L2；`mark_lvl2_swap()` 给过境 flit 增加主环目标（`swapMainRing 0 1 12 13`），`m_secSwapFlag=true`；flit 到 RBRG 时改用 `getThisRingTgt()` 重算下一环，而不是固定路径。
- 12top：ChangeRing/SLLC 的 L1/L2 都开启；`l2SwapInOutTh=64` 但触发条件是 `64*8=512` 拍；`l2SwapDuration=42` 拍；主环为 0/1/12/13。
- 外部实现若第一版不做 swap，必须在“拥塞场景”验收中标注差异；af01 基线若 swap 触发次数很少，可能仍能过 flit 数/路由分布门槛，但尾延迟会偏。

### 6.7 U-turn

`tryUTurn()/canUTurn()/doUTurn()` 只在 `m_isUturn` 的 CS 上启用（HalfRing 端点或显式配置）。12top 所有 ring 都是 FullRing，且没有配置 U-turn CS，因此默认路径不经过 U-turn；外部实现可以先不实现，但保留“HalfRing 端点自环”的拓扑解析。

### 6.8 流控 / cbusy / prob reject

| 机制 | 12top 状态 | 是否改变路由 |
| --- | --- | --- |
| NI token bucket 流控（`flowCtrl_En`） | 关闭（`fc_config.csv FlowCtrlEn false`） | 不改变路径，只限制注入速率 |
| 全局 FlowControlUnit | 关闭 | 不改变路径 |
| `ejectCbusyEn` | ChangeRing 开启（阈值 16/8/8）；其他多数关闭 | 不改变路径，只记录/传递 cbusy |
| `bufCbusyEn` | 多数关闭 | 不改变路径 |
| `probRejectEn` | 24 个 3DIO RSP port（2:3） | 不改变路径，但会增加绕环/延迟 |
| `aic3dioAllTgtEn` | 开启 | **改变目标位图** |
| `d2uSllcAllTgtEn` | IO die 未实例化 | 不适用 |

### 6.9 死锁边界

路由本身不保证无死锁；bufferless ring 的循环等待由 L1/L2 swap 和 RBRG 紧耦合打破，协议层（REQ/RSP/SNP/DAT 依赖）仍需上层保证。外部实现如果只做路由不做 swap，在极端全阻塞场景可能出现 flit 永久绕环；验收时应单独跑“单 NI 阻塞”场景，确认有 e-tag/超时/诊断计数，而不是静默挂死。

## 7. 时序口径

### 7.1 每周期顺序

ESL 的 `TCrossStation::work()` 顺序（`TCrossStation.cpp:58-84`）：

```text
pre_work(UP NI)      # share→head, private→shared, credit 更新
pre_work(DOWN NI)
HighWay::work_phase()  # 取 flit、弹出、tag、注入、swap 标记
NI(UP)::work()         # credit/统计/swap 状态
NI(DOWN)::work()
xfer:
HighWay::xfer_phase()  # 本拍 flit → 邻居管线
NI::xfer()             # RBRG 转发、bridge 交互
```

外部实现可以用“收/仲裁/提交”三段，但必须满足：

- 本拍到达的 flit 只能在**下一拍**被下游 CS 处理（链路延迟按 `Link` 物理延迟）；
- 弹出先于注入（`canInsertAfterRemove=true`）；
- credit 本拍消费、下一拍可见；
- 不在同一拍让一个 flit 跨两个 CS。

### 7.2 延迟组成

| 环节 | 参数 | 12top 典型值 |
| --- | --- | --- |
| 链路 | `Link` 第一个数 | top 2；bottom 1-13（视 ring） |
| NI 输入 | `inLatency` | AIC/COC 0；HA/3DIO 2；SLLC 1；ChangeRing 0 |
| NI 输出 | `outLatency` | AIC 1；COC 1；HA REQ/SNP 1、RSP/DAT 2；3DIO 2；SLLC 1；ChangeRing 4 |
| RBRG 输出 | `outLatency` | 4 |
| 输出 buffer credit | `outBufCrdLat` | 默认 1 |
| 输入 credit | `crdReadyTime` | 默认 2（`shareBufferEn=true` 时 split 路径 bypass，实际按实现） |
| NI→设备 buffer | `ni2DeviceBufSize` | 默认 1 |

**注意**：`m_priDist`/`m_shortestLatencyList` 用的是**路由权重**，不是上表的物理延迟。做延迟预测/验收时不要拿 `priDist` 当周期数。

### 7.3 单 flit 延迟校准

外部实现建议先做“单 flit、空载、同 die、同 ring”的扫描：

```text
inject at src NI → eject at dst NI
measured_cycles = ?
```

用以下公式做初值，再按 ESL 实测校准 `-1` 边界：

```text
同 ring 0-hop:
  inject_to_ring (NI 内部) + sum(link physical latency along path)
  + eject_outLatency + NI2Device/device 侧延迟

1-hop/2-hop:
  上述 + 每次 RBRG 的 (输出 outLatency + 对端 inLatency + 对端注入等待)
```

只要保证 `ready_time` 语义与 ESL 一致（NI 输入 `now+inLatency`、NI 输出 `now+outLatency-1`、链路 `now+link_latency`），单 flit 延迟应能逐拍对齐；剩余差异通常来自 `pre_work`/`xfer` 的相位差。

### 7.4 时钟域

- top ring：2.5 GHz；bottom ring：1.8 GHz；
- Bridge 对设备有 `freqDivision`，设备与 ring 异频时 credit/flit 只在分频点交互；
- 跨 top/bottom 的 3DIO 链路按目标域周期折算；ring 内部只按本域 `nocClkPeriod` 推进。

外部实现按 `01_system_config.md` 的每域周期建事件队列，ring 路由表本身与频率无关，但注入/弹出的“拍”必须按各自域计数。

## 8. 外部实现总体设计

### 8.1 模块划分

```text
┌────────────────────┐
│ ring_config_loader │  manyring/Network_parameter/port_*.toml/common
└─────────┬──────────┘
          ▼
┌────────────────────┐
│ ring_topology      │  Ring, CS, Link(latency/weight), ConnectPoint, Port, Group
└─────────┬──────────┘
          ▼
┌────────────────────┐
│ route_compiler     │  0/1/2-hop + detour + special + group merge
│                    │  输出 RouteTable（可序列化，供离线 diff）
└─────────┬──────────┘
          ▼
┌────────────────────┐     ┌────────────────────┐
│ ring_runtime       │◄───►│ daw_adapter        │ 本地中转 port / detour
│  CS/NI/RBRG/Bridge │     └────────────────────┘
└─────────┬──────────┘
          ▼
┌────────────────────┐
│ ring_stats/trace   │  per-CS/per-NI counters, flit trace
└────────────────────┘
```

### 8.2 配置映射

| 配置 | 运行时实体 | 关键字段 |
| --- | --- | --- |
| `manyring.csv ConnectDev` | `LocalPort` + `Attachment[]` | `port_id`, `device_type`, `(ring,cs,port)[]`, `port_cfg` |
| `manyring.csv ConnectPoint` | `RbrgLink` | `src(ring,cs,port)`, `dst(ring,cs,port)`, `cfg_cc/cw` |
| `manyring.csv portIdGroup` | `Group` | `group_id -> port_id[]` |
| `manyring.csv routingStrategy*` | compiler | `strategy1hop`, `strategy2hop` |
| `Network_parameter{i}.csv` | `RingConfig` | `node_num`, `node_list`, `topology`, `link_latency[cs][dir]`, `route_weight[cs][dir]` |
| `Network_parameter_common.csv` | `RingCommon` | `etagReserveCycle`, `reservedChangeRingSlot`, `changeRingSlotNum`, `inoutStat*` |
| `port_*.toml` | `PortCfg` | buffer 深度、`inLatency/outLatency`、`maxSplitNum`、`l1/l2Swap*`、`dualRing*`、`ratioRouting`、`wrrD2u*`、`probReject*` |
| `daw.cfg` | `DawAdapter` | `getPaPort`, detour enable/ratio/PG list, `3dio_port_by_HApartitionId` |

### 8.3 建议的数据结构

```cpp
using cs_mask_t = uint64_t;

enum Dir : uint8_t { CC = 0, CW = 1, DIR_NUM = 2 };
enum LocalPort : uint8_t { UP = 2, DOWN = 3 };

struct Attachment {
    uint16_t ring;
    uint16_t cs;
    uint8_t  port;          // UP/DOWN
};

struct LocalPort {
    uint32_t full_id;       // die+port，路由表 key
    uint32_t masked_id;     // 0xffff 掩码后的 port
    DeviceType type;
    std::vector<Attachment> atts;  // 1 或 2
    uint16_t group_id;      // 0xffff = 不在组内
    PortCfg cfg[NUM_CHANNEL];
};

struct RouteNode {
    uint16_t ring;
    uint16_t cs;
    uint8_t  port;          // UP/DOWN
    uint8_t  dir;           // 从该节点离开本 ring 的方向/端口
};

struct RoutePath {
    std::vector<RouteNode> nodes;
    uint32_t pri;
    uint32_t sec;
};

struct Route {
    bool reachable = false;
    uint8_t select = 0xff;
    uint8_t detour = 0xff;
    std::vector<RoutePath> paths;
};

// 运行时每个 flit 的路由状态
struct RouteState {
    const Route* route = nullptr;
    uint16_t local_dst_port = 0;   // 本 die 中转 port（路由表 key）
    uint16_t final_tgt_port = 0;   // 真实最终 tgtid
    uint8_t  path = 0;             // routeSelect
    uint8_t  level = 0;            // routerLevel（ring 上为 1/3/5）
    cs_mask_t tgt_cs = 0;          // 首选
    cs_mask_t tgt_all_cs = 0;      // 所有等价
    cs_mask_t tgt_down_cs = 0;     // DOWN 位
    uint8_t  dir = CC;             // 当前环方向
    bool     expanded = false;     // tgt_cs 是否已经并入 tgt_all
    bool     group_target = false;
    uint16_t group_id = 0xffff;
    bool     sec_swap = false;
    bool     once_sec_swap = false;
    bool     vring_detour = false;
};
```

### 8.4 路由编译器

```text
load_config()
build_topology()
  - 建 LocalPort/Attachment/Group
  - 建 RingConfig（物理延迟表 + 权重表）
  - 建 CS 邻接 + RBRG 双向表
  - 建 ringGraph + Floyd

compile_direction_tables()
  - 每 ring 对 weight 图跑 Floyd（严格 <，k 升序）
  - 生成 dir_table[ring][srcCs][dstCs]
  - 应用 Special_Routing

compile_routes()
  - for channel:
      for srcPort in localPorts:
        for dstPort in localPorts:
          for srcAtt in srcPort.atts:
            for dstAtt in dstPort.atts:
              same ring  -> 0-hop
              H<->V     -> 1-hop（每个 ConnectPoint）
              V<->V     -> 2-hop（白名单 + H ring 映射）
                        + detour（同 V group + HA/D2D 或 3DIO/D2D）
  - group_merge()
  - special_route_override()

validate()
  - 每条路径：level 节点 ring 连续、方向来自对应 dir_table
  - 每个 (route,path,level) 在当前 ring 至少有 1 个目标 CS
  - 记录不可达 (src,dst) 列表，供与 ESL diff
```

建议把编译结果序列化成稳定文本/二进制：

```text
route_dump_<die>_<ch>.txt
src: 0x..., dst: 0x..., select: N, detour: M
  path 0: pri=... sec=... [r0 cs0 UP dir=1] [r0 cs1 UP dir=2] ...
  path 1: ...
```

与 ESL 的 `{moduleName}_router_<channel>.txt`（`TMultiRing.cpp:665-681`）做全文/结构化 diff，是最有效的 P0 验收。

### 8.5 运行时状态

每个 `(die, ring, channel, sub)` 维护：

```text
CS[cs]:
  // 本拍
  Flit* cur[2]             // 从链路管线取出的本拍 flit，或本地注入
  // 链路
  LinkPipe in[2]           // 容量 = 对向 outLatency + 1（ESL 语义）
  // 本地 NI
  NI* ni[2]                // UP/DOWN，可能为空
```

每个 NI：

```text
NI:
  PortCfg cfg
  ShareBuffer share          // 12top 所有设备 NI 使用；RBRG 不用
  HeadBuffer head[2]         // cap=1
  PrivateOutBuf out_priv[2]
  SharedOutBuf out_shared
  credits: share_crd, split_crd[2], out_crd, device_crd
  ReserveState reserve       // e-tag
  bool l1_swap, l2_swap
  uint8_t l1_dir, l1_buf_rr
  uint32_t local_ni_token[2] // tryLocalToWay 的起点
  bool group_port; uint16_t group_id
```

RBRG NI 额外：

```text
RbrgNI:
  peer* other_side
  out_buf (13 deep)
  peer_credit[2]             // 对端 head 是否有空
```

### 8.6 每拍算法

用双缓冲避免遍历顺序影响：

```text
tick(ring, ch, sub):
  # 1) 采样：链路管线
  for cs:
    cur[cs][CC] = in_pipe[cs][CC].pop_if_ready(now)
    cur[cs][CW] = in_pipe[cs][CW].pop_if_ready(now)

  # 2) NI pre：share→head / private→shared / credit
  for ni: ni.pre_work(now)

  # 3) CS work（顺序无关，写 next 状态）
  for cs in fixed_order:
    for dir in {CC, CW}:
      f = cur[cs][dir]
      if f == null:
        f = try_inject(cs, dir)          # 本地 NI 候选；含 tag/swap/流控
      if f != null:
        if is_target(f, cs):             # group 优先，其次 tgt_cs 位图
          if try_eject(f, cs, choose_port(f, cs)):
            f = null                     # 弹出成功
        if f != null:
          next_pipe[cs][dir].push(f, now + link_latency[cs][dir])
      # 若弹出失败，f 仍在 cur，下一行会继续 push

  # 4) xfer：提交 next_pipe / NI 输出
  commit(next_pipe)
  for ni: ni.xfer(now)                   # RBRG 转发、bridge 交互

  # 5) 统计/窗口/swap 状态
```

关键细节：

- `try_inject` 只能在本拍 `cur[cs][dir]==null` 时执行；如果弹出成功清空了 `cur`，可以在同一拍注入（先弹后注）。
- `is_target` 的 group 检查先于位图；`tgt_cs` 命中后做路径重选并把 `tgt_cs` 并入 `tgt_all_cs`。
- 弹出失败时**不要**把 flit 留在 CS 的持久状态；它必须在本拍 `push` 到下一跳。
- `next_pipe` 容量不足是配置/编译错误，应 assert 而不是丢 flit。
- RBRG 的 `xfer` 在 `commit` 之后执行，确保下一拍对端 head 可见。

### 8.7 弹出/注入状态机

**弹出**：

```text
try_eject(f, cs, local_port):
  ni = cs.ni[local_port]
  if ni == null: return false
  if ni.l1_swap and !swap_gate_ok(ni, dir): return false
  if !ni.can_accept(f):
      ni.reserve.try_to_tag(dir, now)     # e-tag
      f.eject_failed++
      stats.eject_fail++
      return false
  ni.push_private(f, dir)
  f.ready = now + ni.cfg.out_latency - 1
  f.router_level++                        # 路径结束（设备 NI）
  return true
```

**注入**：

```text
try_inject(cs, dir):
  for ni in scan_order(cs.local_ni_token[dir]):
      if ni == null or !ni.has_head(dir) or !ni.head_ready(now): continue
      f = ni.peek_head(dir)
      if !tag_slot_allows(ni, f, dir): continue
      ni.pop_head(dir)
      cs.local_ni_token[dir] = ni.index
      f.dir = dir
      f.ready = now
      return f
  return null
```

`tag_slot_allows` 按顺序处理：

1. 如果当前方向有 invalid 占位且匹配 `changeRingReserved`/leaf-tag → 替换（可选模块）；
2. 如果 i-tag 条件满足 → 给过路 flit 打 tag（不直接替换 valid）；
3. 否则只有当前方向为空才能注入（由调用方保证）。

### 8.8 跨环

```text
on_eject_to_rbrg(f, rbrg_ni):
  rbrg_ni.out_buf.push(f)
  f.ready = now + rbrg_ni.cfg.out_latency - 1

rbrg_ni.xfer(now):
  for dir:
    if peer.credit[dir] > 0 and out_buf has ready flit:
        f = out_buf.pop(dir)
        advance_route_level(f, next_ring, next_cs)
        peer.push_head(f, dir)       # ready = now + peer.inLatency
```

`advance_route_level` 必须复刻 `TNetworkInterfaceRbrg::pushFlitToOutBuffer()`：

```text
f.level++                       # 1 -> 2
if f.sec_swap || f.once_sec_swap:
    f.once_sec_swap = true
    f.sec_swap = false
    (tgt_cs,tgt_all,tgt_down,dir) = get_this_ring_tgt(next_ring, next_cs, f.local_dst_port)
else:
    node = f.route.paths[f.path].nodes[f.level]
    assert node.ring == next_ring && node.cs == next_cs
    dir = node.dir
f.level++                       # 2 -> 3
recompute_masks(f, next_ring, f.level)
f.dir = dir
```

`get_this_ring_tgt()` 是动态重算版本，按“目标 port 在本 ring 的 attachment / group / 下一 ring”选择目标位图和方向；它与静态 1-hop/2-hop 的路径枚举不同，必须单独实现（`TMultiRing.cpp:1499-1596`）。

### 8.9 Bridge / 设备接口

- 每个设备 port 一个 `Bridge`，内部按 `channel × sub` 维护 `pending_flit` 和 `flit_to_device[ni]`；
- 注入：设备 credit 足够时取 flit，查表/DAW，选 NI，调 `ni.push_flit_to_in()`；
- 弹出：每拍从各 NI 的输出 buffer 取 flit 到 `flit_to_device[ni]`，再按 RR 发往设备；
- 1x2 Bridge 的 NI 选择用 §5.2；`m_selectNiRRList` 初值 0，RR 指针跨注入持续；
- 设备侧 credit 与 NI 输出 buffer 的交互按 `TNetworkInterface::getOutSlotWithCrd()`：
  ```text
  device_credit[ch][sub] + out_buf_capacity - out_buf_size
  ```

### 8.10 计数器与 trace

建议至少输出：

| 计数器 | 口径 |
| --- | --- |
| `inject_ok/fail[cs][ni][dir]` | 本地注入成功/失败 |
| `eject_ok/fail[cs][ni][dir]` | 弹出成功/失败 |
| `recirc[flit]` | 绕环圈数 |
| `hop_count[flit]` | 经过的 CS 数 |
| `route_path[flit]` | routeSelect、level 变化序列 |
| `rbrg_fwd[ring][dir]` | 跨环转发 |
| `tag_count[type]` | e-tag/i-tag/leaf/RBRG |
| `swap_l1/l2` | 触发次数/持续周期 |
| `latency[flit]` | inject→eject（ps 或 cycle） |

flit trace 建议记录：

```text
flit_id, src, final_tgt, local_dst, ch, sub,
inject_cycle, path, select_at_inject,
event: {cs, level, dir, tgt_cs, tgt_all, eject_ok/fail, loop}
```

### 8.11 确定性与并行

- 路由表只读，编译后不再修改；
- 每条 `(ring, ch, sub)` 可以独立并行推进，但同一拍内跨 ring 的 RBRG 转发需要 barrier：先完成本 ring 的 CS work，再统一 commit RBRG；
- CS 处理顺序不影响结果（双缓冲），但以下状态必须固定：
  - `m_localInputTokenList[dir]` 的初始值和更新顺序；
  - `m_selectNiRRList` 的初始值 0；
  - `m_directionRRToken` 的初始值和更新；
  - WRR arbiter 的初始相位（`std::hash` 种子）；
- 如果多线程，使用“每 ring 单线程 + 全局 barrier”最稳；不要在不同 ring 之间共享可变路由状态。

### 8.12 性能与内存

- 热路径只做位图、指针、固定大小数组；不要在每个 CS 每拍查 `unordered_map`；
- 路由表全量路径只在编译期存在；运行时每个 flit 只保留 `const Route*` + `path/level`；
- 对每个 `(route,path,level)` 预计算 `tgt_all/tgt_down` 和 `best_path_at_cs[]`，可把每 CS 的路径扫描降到 O(1)；
- 估计：bottom 28 ring × 6 sub × ~30 CS × 2 dir ≈ 1 万级 slot，af01 ~4.3 万拍，每拍万级操作，C++ 单线程可承受；先保证正确，再考虑多线程。

### 8.13 断言与自检

编译期：

- `CS_NUM <= 64`；
- 每个 `ConnectPoint` 的两侧 CS 存在、端口合法；
- 每条路径 level 的 ring 连续，`dir` 与 `dir_table` 一致；
- 每个 `(route,path,level)` 在当前 ring 至少有一个目标 CS；
- 不可达 `(src,dst)` 列表与 ESL 一致。

运行期（debug 模式）：

- flit 的 `local_dst_port` 在当前 ring 的路径中可达；
- 每次换环后 `level` 递增 2，节点匹配；
- 弹出目标 CS 确实在 `tgt_cs` 或 group 中；
- 无 flit 丢失/重复（按 `flit_id` 守恒）；
- `in_pipe` 不溢出。

## 9. 分阶段落地与验收

### 9.1 阶段

| 阶段 | 内容 | 退出条件 |
| --- | --- | --- |
| P0 | 配置解析、拓扑、方向表、0/1/2-hop/detour/group 编译 | 路由 dump 与 ESL `router_<ch>.txt` 的 reachable/select/路径集合一致 |
| P1 | 空载 ring 运行时：CS 本拍 flit、链路延迟、注入/弹出、RBRG | 单 flit 全 pair 扫描，hop/level 序列一致，无绕环 |
| P2 | NI buffer/credit、e-tag、i-tag、L1/L2 swap、双 ring RR | 单 NI 阻塞场景无丢 flit；swap 触发/恢复与 ESL 对齐 |
| P3 | af01 全芯片、DAW/detour/WRR、prob reject | 路由分布 100%，flit 数 ≤1%，REQ p50 ≤5% |

### 9.2 测试矩阵

| 测试 | 方法 | 通过标准 |
| --- | --- | --- |
| 拓扑 | 对比 ring/CS/device/ConnectPoint/group 计数 | 逐项等于配置 |
| 路由表 | 生成同格式 dump，与 ESL 对比 | reachable 集合、selectId、每条 path 的节点/方向/pri/sec 一致 |
| 0-hop 扫描 | 同 ring 所有 src→dst 单 flit | 在目标 CS 首次命中即弹出，无绕环 |
| 1-hop 扫描 | H↔V 所有 src→dst | level 1→3，目标 CS 正确，路径选择与 strategy 一致 |
| 2-hop 扫描 | 白名单 V↔V | level 1→3→5；非白名单组合保持不可达 |
| Detour | 配置 detour 的 src/tgt | routeSelect=detour idx，路径 H11/H10 正确 |
| 阻塞 | 填满目标 NI 输出 | flit 绕环、e-tag 预留、最终弹出；无丢失/重复 |
| 双 ring RR | HA/3DIO 等长路径 | NI 选择序列与 ESL 的 RR 一致 |
| af01 | 12top_2bot 基线 | 路由分布 100%；flit 数 ≤1%；p50 延迟 ≤5% |

### 9.3 与 ESL 对比的具体产物

1. `router_Req.txt` / `router_Rsp.txt` / `router_Snp.txt` / `router_Dat.txt`：ESL 在 `createRouter()` 末尾输出；外部生成同名格式，逐行 diff。
2. `RingPerf` 日志：按 CS/方向的 busy/valid/eject fail/inject fail/loop 计数；外部输出同口径。
3. 单 flit trace：至少覆盖 0/1/2-hop 各 100 组，记录 `routeSelect/routerLevel/tgtCs/eject CS`。

### 9.4 风险与待确认

| 风险 | 说明 | 建议 |
| --- | --- | --- |
| `Link` 双数值 | 物理延迟和路由权重不同；混用会导致方向/延迟都错 | 建两张图，dump 时分别标注 |
| top 无 RBRG | ring0/ring1 只能通过 COC 组端口互通 | 不要为 top 生成 H-H 路径 |
| 2-hop 白名单 | 代码没有 HA↔HA/3DIO↔3DIO/D2D↔D2D；文档 03 写“8 类”，代码实际 9 类 | 以 `TMultiRing.cpp:931-981` 为准 |
| bottom `etagReserveCycle` 未配置 | `Network_parameter_common.csv` 无该项，`reset()` 未初始化 | 先按 0 实现并记录；与 ESL 实测确认 |
| WRR 初始相位 | `std::hash` 种子依赖实现 | 固定工具链或导出相位 |
| group 路径合并 | 可能把另一条 ring 的路径并入；单 NI 需校验起点 ring | 运行期 assert，不要静默 |
| i-tag/leaf-tag 细节 | 只对 invalid 占位替换，valid flit 只打标 | 第一版先 e-tag + 空位注入，P2 再补 |
| swap | L1/L2 改变注入方向和目标 | 若第一版不做，验收需标注差异 |

## 附录 A. 常用 ID / 端口速查

| 项 | 值 |
| --- | --- |
| top AIC | `0x0-0x13`，偶数 ring0、奇数 ring1 |
| top COC | `0x40-0x4f`，成对 `0x40/0x41` … `0x4e/0x4f` |
| bottom 3DIO | `0x100-0x15f`（96 个） |
| bottom HA | `0x200-0x25f`（96 个） |
| bottom STARS | `0x280` |
| bottom SDMAM | `0x288-0x28f` |
| bottom D2D | `0x00-0x1f`（32 个，成对 group 0-15） |
| bottom D2U | `0x20-0x2f`（16 个） |
| top ring | 2 × 21 CS，H ring |
| bottom ring | 12 H（0-11）+ 16 V（12-27），840 CS |
| 12top swap 主环 | 0、1、12、13 |

## 附录 B. 源码/配置索引

- 路由结构与常量：`esl/MODEL/chi_interface/include/chi_common.h:111-311`；`esl/MODEL/Ring/include/chi_ring_common.h:40-80`
- 路由表生成：`esl/MODEL/Ring/src/TMultiRing.cpp:576-1270`、`:1499-1596`
- 注入路由：`esl/MODEL/Ring/src/TNetworkInterface.cpp:414-655`
- RBRG：`esl/MODEL/Ring/src/TNetworkInterfaceRbrg.cpp:83-195,233-311`
- Bridge/DAW：`esl/MODEL/Ring/src/TBridge.cpp:426-717`
- CS 仲裁/弹出/注入：`esl/MODEL/Ring/src/TCsHighWay.cpp:235-288,355-820,1037-1351`
- NI 缓冲/仲裁：`esl/MODEL/Ring/src/TNetworkInterfaceBase.cpp:83-437,619-720`
- 单环方向表/链路解析：`esl/MODEL/Ring/src/TRingConfig.cpp:139-180,501-545`
- Floyd：`esl/MODEL/Ring/include/common.h:89-157`
- e-tag：`esl/MODEL/Ring/src/TReserveState.cpp:40-110`
- 12top 配置：`export_dv200_12top_2bot/parameter_AI_top/ring_cfg/`、`parameter_AI_bottom/ring_cfg/`、`parameter_AI_bottom/daw.cfg`
- swap：仓库根 `DV200_RING_SWAP_MECHANISM.md`
- NI 流控：`docs/dv200_external_impl/13_ring_ni_flow_control.md`

## 附录 C. 与 03 文档的差异/补充

| 项 | `03_ring_noc.md` | 本文补充 |
| --- | --- | --- |
| 2-hop 组合 | 写“8 类组合” | 代码实际 9 类，且没有 HA↔HA/3DIO↔3DIO/D2D↔D2D |
| `Link` 数值 | 未区分物理延迟/权重 | 明确两个数分别用于时序和路由 |
| top 跨 ring | 只说 2 条 H ring | 明确 top 无 ConnectPoint，跨 ring 由 COC group 完成 |
| bufferless 资源 | 给 NI buffer 深度 | 明确 CS 只有本拍 flit、不是队列；弹出失败绕环 |
| 外部实现 | 只给验收口径 | 给数据结构、编译流程、每拍算法、风险清单 |

> 如果本文与代码冲突，以代码为准；如果与 `01` 的数值冲突，以 `01` 为准。
