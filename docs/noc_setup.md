# DV200 12-top-2-bot NoC Setup 分析文档

> 本文档基于 `ESL-CA-Model-Ring` 工程（SystemC ESL 模型）对 DV200 芯片 **12 top die + 2 bottom die** 3D 堆叠形态下的 NoC 硬件配置进行梳理。
>
> 配置根目录：`TOP/top_Davinci/export_dv200_12top_2bot/`
> - Top die 配置：`parameter_AI_top/`
> - Bottom die 配置：`parameter_AI_bottom/`

---

## 目录

1. [NoC 模型与配置体系](#1-noc-模型与配置体系)
2. [总体架构：12-top-2-bot](#2-总体架构12-top-2-bot)
3. [Top Die NoC Setup](#3-top-die-noc-setup)
4. [Bottom Die NoC Setup](#4-bottom-die-noc-setup)
5. [路由策略](#5-路由策略)
6. [端口参数（Port 配置）](#6-端口参数port-配置)
7. [3DIO / 跨 Die 互联](#7-3dio--跨-die-互联)
8. [多芯片互联（2 芯片）](#8-多芯片互联2-芯片)
9. [时钟与系统参数](#9-时钟与系统参数)

---

## 1. NoC 模型与配置体系

DV200 的 NoC 采用 **MULTI_RING（多环）** 结构，由 C++ SystemC 模型实现（`MODEL/`），配置通过 TOML/CSV 文件驱动。核心对象：

| 对象 | 说明 |
|---|---|
| `TMultiRing` | 多环网络管理器，解析 `manyring.csv`，创建环、桥接、生成路由 |
| `TRing` | 单个物理环，内含每通道一个 `TNetwork` |
| `TNetwork` | 单通道（Req/Rsp/Snp/Dat）网络，含 21~38 个 CrossStation (CS) |
| `TCrossStation` | 环上站点，可挂载设备端口（ConnectDev）或环间连接点（ConnectPoint） |
| `TBridge` | 设备与环之间的桥接器（1x1 或 1x2 bridge） |
| `CHANNEL` | Req / Rsp / Snp / Dat 四个 CHI 通道，各自有子通道数 |

**通道与子通道**（`manyring.csv` 第一行）：

```csv
sub_channel_cnt req 1 rsp 2 snp 1 dat 2
```

即 Req/Snp 各 1 个子通道，Rsp/Dat 各 2 个子通道。

**端口方向枚举**（`MODEL/include/chi_ring_common.h`）：`LEFT_PORT=0, RIGHT_PORT, UP_PORT, DOWN_PORT, SIDE_PORT, RR_PORT`。

**设备类型枚举**（按端口号区间判定，`TMultiRing::devTypeByPort`）：

| Die 类型 | 端口区间 | 设备类型 |
|---|---|---|
| AI_TOP_DIE | `0x00 ~ 0x3f` | AIC |
| AI_TOP_DIE | `0x40 ~ 0x7f` | COC |
| AI_BOTTOM_DIE | `0x00 ~ 0x1f` | SLLC_D2D |
| AI_BOTTOM_DIE | `0x20 ~ 0x3f` | SLLC_D2U |
| AI_BOTTOM_DIE | `0x100 ~ 0x17f` | 3DIO |
| AI_BOTTOM_DIE | `0x200 ~ 0x27f` | HA |
| AI_BOTTOM_DIE | `0x280 ~ 0x287` | STARS |
| AI_BOTTOM_DIE | `0x288 ~ 0x28f` | SDMAM |
| AI_BOTTOM_DIE | `0x290 ~ 0x29f` | L3T |
| IO_DIE | `0x00 ~ 0x3f` | SLLC_D2U |

---

## 2. 总体架构：12-top-2-bot

DV200 采用 **12 top die + 2 bottom die** 的 3D 堆叠封装：

- **Top die（AI die，12 颗）**：承载 AIC（AI Core）/AIV（AI Vector）/COC（计算簇）等计算资源。每个 top die 内部有 **2 个 HRing**，共 **20 个 AIC 端口** 与 **16 个 COC 端口**。
- **Bottom die（IO/Memory die，2 颗）**：承载 HBM 内存控制器（HA）、D2D/D2U SLLC、L3 Tag/Dat、STARS 等。每个 bottom die 内部有 **12 个 HRing + 16 个 VRing** 共 28 个环。
- **3DIO**：top die 与 bottom die 之间的垂直互联通道（3D 堆叠 IO），top die 的计算请求通过 3DIO 进入 bottom die 访问 HBM。

> 说明：配置目录命名为 `12top_2bot`，但实际可运行模型以"2 die"（1 top + 1 bottom）为一组，通过 `env_cfg.py` 中的 `Die_num`、`Chip_m_num`、`Chip_n_num` 参数扩展到多 die/多芯片（见第 8 节）。

---

## 3. Top Die NoC Setup

配置文件：`parameter_AI_top/`

> 本节的环结构、环拓扑、设备挂载与端口参数已与真实配置逐项核对：`docs/top_ring_cfg/ring_cfg/`（10 个文件，取自 `TOP/top_Davinci/export_dv200_12top_2bot/parameter_AI_top/ring_cfg/`，单文件备份 `docs/top_ring_cfg/ring_cfg_all.condensed.txt`）。该目录不含 `TopologyAndIDMap.cfg`、`mux3dio.cfg`、`daw.cfg`，3.4 节与 7.2 节中来自这些文件的内容仍未核对。

### 3.1 环结构（`ring_cfg/manyring.csv`）

```csv
sub_channel_cnt req 1 rsp 2 snp 1 dat 2
ring_cnt 2
Hring_cnt 2
```

- **2 个 HRing**（ring 0、ring 1），无 VRing（文件中没有 `Vring_cnt` 行）。
- 注释：`CS9 for RBIST, CS10 for MN, CS20 for DISP`（这些 CS 保留给测试/管理单元；三者在 manyring.csv 中都没有 ConnectDev，只以注释形式出现）。
- 文件其余内容只有 36 条 `ConnectDev`（20 AIC + 16 COC）和 8 条 `portIdGroup`；没有 `ConnectPoint`（无环间桥 RBRG）、没有 3DIO `ConnectDev`，目录中也没有 `port_3dio.toml` / `port_ChangeRing_*.toml`。

### 3.2 环拓扑（`Network_parameter0.csv` / `Network_parameter1.csv`）

两个环拓扑完全一致（`Network_parameter0.csv` 与 `Network_parameter1.csv` 逐字节相同；`_Dat`、`_Req` 两两之间也只差文件末尾换行）：

```csv
CS_NUM 21
Node_list  0 1 2 ... 20
Topology FullRing
Link (CS 0  1) (CS 1  0) 2 1
...
Link (CS 20 1) (CS 0  0) 2 0
```

- **21 个 CrossStation**（CS0~CS20），FullRing 环形拓扑，21 条 `Link`。
- `Link (CS a 1) (CS b 0) <latency> <weighted_latency>`：CS a 的 RIGHT 口（port 1）连 CS b 的 LEFT 口（port 0）。`TRingConfig.cpp:146-186`：`latency` 写入 `m_linkLatencyList`，是物理链路延迟；行内带第 9 个字段时，路由用的 `m_topologyGraphList` 取 `weighted_latency` 而不是 `latency`。

| 链路 | latency | weighted_latency | 链路 | latency | weighted_latency |
|---|---|---|---|---|---|
| CS0→CS1 | 2 | 1 | CS11→CS12 | 1 | 1 |
| CS1→CS2 | 2 | 1 | CS12→CS13 | 1 | 1 |
| CS2→CS3 | 2 | 1 | CS13→CS14 | 3 | 1 |
| CS3→CS4 | 3 | 1 | CS14→CS15 | 1 | 1 |
| CS4→CS5 | 1 | 1 | CS15→CS16 | 3 | 1 |
| CS5→CS6 | 3 | 1 | CS16→CS17 | 2 | 1 |
| CS6→CS7 | 1 | 1 | CS17→CS18 | 2 | 1 |
| CS7→CS8 | 1 | 1 | CS18→CS19 | 2 | 1 |
| CS8→CS9 | 2 | 1 | CS19→CS20 | 3 | 1 |
| CS9→CS10 | 3 | **0** | CS20→CS0 | 2 | **0** |
| CS10→CS11 | 2 | **0** | | | |

- 链路延迟 1~3 周期，一圈合计 42 周期；`weighted_latency` 在与保留 CS 相连的 CS9-CS10、CS10-CS11、CS20-CS0 上为 0，其余为 1，即路由选方向时按跳数计、经过保留 CS 的段不计。
- 公共配置（`Network_parameter_common.csv`）：

```csv
reservedChangeRingSlot false
reservedChangeRingSlotNum 2
justCcRingSlot true
etagReserveCycle 10
```

- 通道特定配置（模型按 `Network_parameter_common.csv` → `Network_parameterN.csv` → `Network_parameterN.csv_<通道>` 的顺序读取，见 `TRingConfig.cpp:29-32`；`_Dat` / `_Req` 先完整重复一遍上面的 CS_NUM / Node_list / Topology / Link，再追加通道专用行；Rsp、Snp 没有专用文件）：
  - `Network_parameter{0,1}.csv_Req`：`flowCtrl_En false`，`flowCtrl_Static_Rate 72`，`flowCtrl_Credit 4`，`flowCtrl_Static_CS 0x55555 0`（UP NI 位图 / DOWN NI 位图）；`flowCtrlLevel 8 16 24 32 40 48 56`，`flowCtrlWindow 64`，`flowCtrlTimeoutLine 128`，`flowCtrlSpreadCnt 8`。
  - `Network_parameter{0,1}.csv_Dat`：`reservedChangeRingSlot true`，`sta_leaf_tag_cc_cs 0 2 4 6 8`，`sta_leaf_tag_cw_cs 1 3 5 7 9`，`dyn_leaf_tag_en true`（`dyn_leaf_tag_monitor_window 100`，`dyn_leaf_tag_th 80 90 95`，`dyn_leaf_tag_num 1 2 3`）。

### 3.3 设备挂载（`manyring.csv` ConnectDev）

**20 个 AIC 端口**（端口 0x0~0x13，偶数挂 ring0、奇数挂 ring1）。"10 个 AIC、每个 AIC 2 个逻辑端口"来自 `TopologyAndIDMap.cfg` 的 `port_cnt_per_aic 2`，不在 ring_cfg 中，哪两个端口属于同一个 AIC 未核对：

| AIC 端口 | Ring | CS |
|---|---|---|
| 0x0, 0x2, 0x4, 0x6, 0x8 | 0 | 0, 2, 4, 6, 8 |
| 0xa, 0xc, 0xe, 0x10, 0x12 | 0 | 11, 13, 15, 17, 19 |
| 0x1, 0x3, 0x5, 0x7, 0x9 | 1 | 0, 2, 4, 6, 8 |
| 0xb, 0xd, 0xf, 0x11, 0x13 | 1 | 11, 13, 15, 17, 19 |

**16 个 COC**（端口 0x40~0x4f，偶数挂 ring0、奇数挂 ring1）：

| COC 端口 | Ring | CS |
|---|---|---|
| 0x40, 0x42, 0x44, 0x46 | 0 | 1, 3, 5, 7 |
| 0x48, 0x4a, 0x4c, 0x4e | 0 | 12, 14, 16, 18 |
| 0x41, 0x43, 0x45, 0x47 | 1 | 1, 3, 5, 7 |
| 0x49, 0x4b, 0x4d, 0x4f | 1 | 12, 14, 16, 18 |

所有设备均通过 **UP 端口** 以 1x1 方式挂载（`ConnectDev <Type> <portId> (<ring> <cs> UP)×4 <cfg>`，每个设备 4 组 × 3 元组 = 12 个数值，对应 Req/Rsp/Snp/Dat 4 个通道，4 组完全相同）。没有设备挂 DOWN，所有 CS 的 DOWN 槽位都空着。`<cfg>` 写作 `./parameter_AI_top/ring_cfg/port_aic.toml` / `port_coc.toml`。

例：

```csv
ConnectDev AIC 0x0    0 0   UP   0 0   UP   0 0   UP   0 0   UP   ./parameter_AI_top/ring_cfg/port_aic.toml
ConnectDev COC 0x41  1 1   UP   1 1   UP   1 1   UP   1 1   UP   ./parameter_AI_top/ring_cfg/port_coc.toml
```

**portIdGroup**（COC 端口分组，用于路由合并/负载分担；每组是同一 CS 上 ring0 / ring1 的两个 COC 端口）：

| 组 | 端口 | CS | 组 | 端口 | CS |
|---|---|---|---|---|---|
| 0 | 0x40 0x41 | 1 | 4 | 0x48 0x49 | 12 |
| 1 | 0x42 0x43 | 3 | 5 | 0x4a 0x4b | 14 |
| 2 | 0x44 0x45 | 5 | 6 | 0x4c 0x4d | 16 |
| 3 | 0x46 0x47 | 7 | 7 | 0x4e 0x4f | 18 |

### 3.4 系统级配置（`TopologyAndIDMap.cfg`）

```text
noc_type                MULTI_RING
chip_version            1982
aicore_type             V200
ai_core_port_list       0x0 ... 0x13          # 20 个 AIC 端口
ai_vector_port_list     0x0 ... 0x13 重复两遍  # 40 个 AIV 端口
port_cnt_per_aic        2
stars_port_id           0x280
ts_port_id              0x100
system_dma_id           0x288
dsa_port_id             0x806
l2buf_per_port          1
hhaChiPortNum           1
ai_core_ca_en           true
ai_vector_ca_en         true
mem_type                HBM_HHA
ai_flit_min_size        64
noai_flit_min_size      64
noc_clk_frequency       2.5
aic_clk_frequency       1.5
hha_clk_frequency       2.2
```

其他：`system_setup.cfg` 中 `cluster_no 8`、`L3_tag_num 4`、`L3_dat_num 4`、`main_clk_period 16`；`davinci.csv` 中 `flitSize 9`、`addrMask 0x000000ffffffffff`。

---

## 4. Bottom Die NoC Setup

配置文件：`parameter_AI_bottom/`

### 4.1 环结构（`ring_cfg/manyring.csv`）

```csv
sub_channel_cnt req 1 rsp 2 snp 1 dat 2
ring_cnt 28
Hring_cnt 12

routingStrategy1Hop 2    # 0: 1st part shortest; 1: 2nd part shortest; 2: total path shortest
routingStrategy2Hop 0    # 0: 1+3 part shortest
swapMainRing 0 1 12 13
aic3dioAllTgtEn 1
```

- **28 个环** = **12 个 HRing（ring 0~11）** + **16 个 VRing（ring 12~27）**。
- `swapMainRing 0 1 12 13`：主环交换（4 个交换主环，用于负载均衡）。
- `aic3dioAllTgtEn 1`：AIC 到 3DIO 全目标使能。

### 4.2 环拓扑（`Network_parameter0~27.csv`）

| 环 ID | 类型 | CS_NUM | 说明 |
|---|---|---|---|
| 0, 1, 4, 5, 10, 11 | HRing | 25 | FullRing |
| 2, 3, 6, 7, 8, 9 | HRing | 24 | FullRing |
| 12, 13 | VRing | 37 | FullRing |
| 14~25 | VRing | 33 | FullRing |
| 26, 27 | VRing | 38 | FullRing |

HRing 示例（`Network_parameter0.csv`，CS_NUM 25，FullRing）：链路延迟 2~4 周期，`weighted_latency` 多为 6~7，个别链路为 50（如 CS12-CS13、CS24-CS0，加权权重高，标识主交换位置）。VRing 示例（`Network_parameter12.csv`，CS_NUM 37）：链路延迟 1~7 周期，`weighted_latency` 3~13。

公共配置（`Network_parameter_common.csv`）：

```csv
reservedChangeRingSlot false
reservedChangeRingSlotNum 2
```

### 4.3 环间连接（ConnectPoint：H <-> V）

Bottom die 的 **HRing 与 VRing 之间**通过 ConnectPoint（RBRG 环间桥）互连，配置格式：

```csv
ConnectPoint <srcRing> <srcCs> <srcPort> <dstRing> <dstCs> <dstPort> <srcCfg> <dstCfg>
```

每个 ConnectPoint 用一对 `port_ChangeRing_cc.toml` / `port_ChangeRing_cw.toml` 配置（CC=逆时针，CW=顺时针，主要区别在 Dat 通道 `l1SwapDirection`：CC=0，CW=1）。

**连接规律**：每个 HRing 与多个 VRing 相连，VRing 与 HRing 的连接点分布在两侧（CS 0/23/22/... 等），例如：

```csv
# ring0 (HRing) 与多个 VRing 连接示例
ConnectPoint  0   0    UP    12  16  UP   ...port_ChangeRing_cc.toml
ConnectPoint  0   23   UP    12  19  UP   ...port_ChangeRing_cw.toml
ConnectPoint  0   22   UP    14  14  UP   ...
ConnectPoint  0   2    UP    14  17  UP   ...
```

**关键规则**（模型代码 `generate1HopRouter`/`generate2HopRouter`）：
- H->V 或 V->H 为一跳路由（`generate1HopRouter`）；
- V->H->V 为两跳路由（`generate2HopRouter`），且对设备类型有路径限制（见第 5 节）；
- 环间桥在模型中称为 RBRG（Ring Bridge / ChangeRing）。

### 4.4 设备挂载（`manyring.csv` ConnectDev）

**D2D_SLLC（32 个，端口 0x00~0x1f）**——连接相邻 VRing 的 SLLC，每 2 个端口一组（portIdGroup 0~15）：

```csv
portIdGroup  0   0x00 0x01
portIdGroup  1   0x02 0x03
...
portIdGroup  15  0x1e 0x1f
```

挂载位置：VRing 12~27 的 CS0 及 CS32/36/37。示例：

```csv
ConnectDev D2D_SLLC 0x00  12  0  UP ...
ConnectDev D2D_SLLC 0x01  12  36 UP ...
ConnectDev D2D_SLLC 0x02  13  0  UP ...
...
ConnectDev D2D_SLLC 0x1f  27  37 UP ...
```

**D2U_SLLC（10 个，端口 0x20~0x29）**——连接相邻 VRing 的 SLLC（D2U = Die-to-Up，与 top die 通信），挂载在 VRing 12~27 的 CS16/18 等位置，部分端口使用 DOWN 端口：

```csv
ConnectDev D2U_SLLC 0x20  12  18 UP  13 18 UP  ...
ConnectDev D2U_SLLC 0x21  13  18 DOWN  14 16 UP ...   # 使用 DOWN 端口
ConnectDev D2U_SLLC 0x22  15  16 UP  16 16 UP ...
...
```

**HA（96 个，端口 0x200~0x25f）**——HBM 内存控制器代理，挂载在 VRing 12~27 上：

```csv
ConnectDev HA 0x200  12  5 UP  13 5 UP ...
ConnectDev HA 0x201  12  6 UP  13 6 UP ...
...
ConnectDev HA 0x25f  26  19 UP  27 19 UP ...
```

其中 8 个 HA 端口（0x205, 0x211, 0x21d, 0x229, 0x23b, 0x247, 0x253, 0x25f）使用 `port_ha_special_routing.toml`（Rsp/Dat 通道启用 `ha_special_routing`）。

**3DIO（64 个，端口 0x100~0x15f）**——top-bottom die 垂直互联端口，挂载在 HRing 和 VRing 上（详见第 7 节）。

**STARS（1 个，端口 0x280）**——系统跟踪/遥测：

```csv
ConnectDev STARS 0x280  12  4 UP  13 4 UP ...
```

### 4.5 系统级配置（`TopologyAndIDMap.cfg`）

```text
noc_type                MULTI_RING
chip_version            1982
ddr_version             hbm_v121
ai_core_port_list       被注释（bottom die 无 AIC）
ai_vector_port_list     被注释
l3_tag_port_list        0x290 0x291
l3_dat_port_list        0x294 0x295
stars_port_id           0x280
ts_port_id              0x488
l2buf_per_port          0
hhaChiPortNum           0
sdma_ca_en              true
mem_type                HBM_HHA
ai_flit_min_size        128
noai_flit_min_size      64
noc_clk_frequency       1.8
aic_clk_frequency       1.4
hha_clk_frequency       1.8
```

`system_setup.cfg`：`cluster_no 8`、`L3_tag_num 4`、`L3_dat_num 4`、`main_clk_period 16`、`hha_clk_period 32`、`dmc_clk_period 15`。

`Afifo.cfg`：REQ/RSP/SNP/DAT Latency 6，Depth 15（跨时钟域 FIFO）。

---

## 5. 路由策略

模型在 `TMultiRing::pickSrcRouteDst` 中按源/目的环关系分三类生成路由：

### 5.1 0 跳路由（同环）

`generate0HopRouter`：源与目的在同一个环上，按最短路径（`m_shortestLatencyList`）在环内直接路由。

### 5.2 1 跳路由（H <-> V）

`generate1HopRouter`：源在 HRing、目的在 VRing（或反之），通过最近的 ConnectPoint 换环一次。

- `routingStrategy1Hop = 2`：选择"总路径最短"（1st part + 2nd part 之和最小）的连接点。
- 换环点（RBRG）从 `m_connectRingVec`（ConnectPoint 列表）中选出，优先离源最近、再离目的最近（或反之）。

### 5.3 2 跳路由（V -> H -> V）

`generate2HopRouter`：源和目的都在 VRing 上（不同 VRing），需经 HRing 中转。

- `routingStrategy2Hop = 0`：选择"1st + 3rd part 最短"。
- **设备类型路径限制**（`generate2HopRouter` / `generateVringDetourRouter` 中）：
  - 允许：HA <-> D2D、3DIO <-> D2D、HA <-> D2U、3DIO <-> D2U 等（模型注释列出允许的路径组合）。
  - 即 VRing 间流量主要面向内存（HA）与跨 die 通信（D2D/D2U/3DIO），普通设备不经 VRing 互转。

### 5.4 特殊路由（SpecialRoute）

`manyring.csv` 支持 `SpecialRoute` 项（模型 `TMultiRing::parseSpecialRoute`），可对指定 `(channel, srcPort, dstPort)` 强制指定路由路径（`Route` 序列）或禁止可达（`Choice 0`）。HA 的 `port_ha_special_routing.toml` 中 `ha_special_routing`（rsp/dat=true）即用于将 Rsp/Dat 响应按固定规则回程。

### 5.5 HA 到 HRing 的映射（模型代码 `generate2HopRouter`）

模型中使用固定的 HRing 分组辅助 detour 路由：

```cpp
hring_forward_group0 = {8, 8};
hring_forward_group1 = {9, 9};
hring_backward_group0 = {11};
hring_backward_group1 = {10};
vring_group_map[16] = {0,1,0,1, 2,3,2,3, 4,5,4,5, 6,7,6,7};  // ring12~27
```

VRing 12~19 中偶数环对应 group0、奇数环对应 group1；VRing 20~27 相反。

---

## 6. 端口参数（Port 配置）

各设备的 TOML 端口参数（`shareBufferDepth`/`outputBufferDepth`/`maxSplitNum`/`inLatency`/`outLatency` 等）。

### 6.1 Top die

（已与 `docs/top_ring_cfg/ring_cfg/port_{aic,coc}.toml` 核对；两个文件都没有 l1Swap / l2Swap / bufCbusy 项，取 `TPortConfig` 默认值。）

**`port_aic.toml`**：`insertAfterRemoval true`、`itagThreshold 64`、`shareBufferEn true`、`singleSplitEn false`、`doubleSplitEn false`、`splitBufferDepth 0`、`inLatency 0`、`outLatency 1`、`ejectCbusyEn false`、`ejectCbusyWindowSize 64`。

| 通道 | shareBufferDepth | maxSplitNum | outputBufferDepth |
|---|---|---|---|
| req | 13 | 2 | 9 |
| rsp | 9 | 2 | 9 |
| snp | 13 | 2 | 9 |
| dat | 11 | 1 | 14 |

**`port_coc.toml`**：`insertAfterRemoval true`、`itagThreshold 64`、`shareBufferEn true`、`singleSplitEn false`、`doubleSplitEn false`、`splitBufferDepth 0`、`inLatency 0`、`outLatency 1`、`broadcastSplitEn true`（广播拆分使能，COC 多播场景）、`outputBufferDepth 8`（写在 `[common]`，四个通道共用）。

| 通道 | shareBufferDepth | maxSplitNum |
|---|---|---|
| req | 14 | 1 |
| rsp | 14 | 2 |
| snp | 14 | 1 |
| dat | 22 | 1 |

### 6.2 Bottom die

**`port_ha.toml`**：`shareBufferEn true`、`shareBufferDepth 14`、`inLatency 2`、`dualRingRRFlag true`、WRR D2U 权重：`ringIds [12,14,16,18,20,22,24,26]`、`weights [1×10]`。

| 通道 | maxSplitNum | outputBufferDepth | outLatency |
|---|---|---|---|
| req | 2 | 10 | 1 |
| rsp | 2 | 6 | 2 |
| snp | 2 | 10 | 1 |
| dat | 1 | 12 | 2 |

**`port_ha_special_routing.toml`**：同 `port_ha.toml`，但增加 `ha_special_routing`：req/snp=false，rsp/dat=true。

**`port_sllc_d2d.toml`**：`l1SwapEn true`、`l1SwapDirection 2`、`l1SwapOutBufferThLow 9`、`l1SwapOutBufferThHigh 11`、`l2SwapEn true`、`l2SwapInOutTh 64`、`l2SwapDuration 42`；`sllc_special_routing`：req/snp/dat=true，rsp=false；WRR D2U：`ringIds [12..27]`。

**`port_sllc_d2u.toml`**：无 special routing，其余类似 d2d。

**`port_ChangeRing_cc.toml` / `port_ChangeRing_cw.toml`**（RBRG 环间桥端口）：`shareBufferEn false`、`outputBufferDepth 15`、`outLatency 4`、`inLatency 0`、`l1SwapEn true`（阈值 high 8 / low 6）、`l2SwapEn true`（64/42）、`ejectCbusyEn true`（window 64）；Dat 通道 `l1SwapDirection`：CC=0、CW=1。

**`port_3dio.toml`**：`inLatency 2`、`outLatency 2`、`dualRingRRFlag true`；shareBufferDepth req 18 / rsp 14 / snp 18 / dat 16；outputBufferDepth req 9 / rsp 9 / snp 9 / dat 14；WRR D2U：`ringIds [0,2,4,6,8,10,12,14,16,18,20,22,24,26]`。

**NixBar（交叉开关）配置**：
- `nixbar_common.toml`：mode crossbar，left/right_port_num 2，`xbar_share_buf_depth 16`。
- `nixbar_merge.toml`：`xbar_share_buf_depth 24`。
- `nixbar_dis_rport0.toml`：right_port_en `[false, true]`（禁用 right 端口 0）。

**`mux3dio.cfg`**（3DIO 多路复用器）：`p_3dio_port_cnt 1`、`p_ring_port_cnt 0`、`p_frequency 2.5`、rx/tx 各通道 buffer 5、pipe 20、`p_resource_pool_size 2048`、`p_interleave_size 512`。

---

## 7. 3DIO / 跨 Die 互联

### 7.1 3DIO 端口布局（Bottom die，64 个端口 0x100~0x15f）

3DIO 是 top die 与 bottom die 之间的物理桥接通道。每个 3DIO 端口通过 ConnectDev 同时挂到 **一对环**（每个端口 8 组三元组 = 2 环 × 4 通道），示例：

```csv
# 端口 0x100：挂 ring0(HRing) CS24 与 ring1(HRing) CS24
ConnectDev 3DIO 0x100  0  24 UP  0  24 UP  0  24 UP  0  24 UP  1  24 UP  1  24 UP  1  24 UP  1  24 UP  port_3dio.toml
# 端口 0x101：挂 ring12(VRing) CS15 与 ring13(VRing) CS15
ConnectDev 3DIO 0x101  12 15 UP  12 15 UP  12 15 UP  12 15 UP  13 15 UP  13 15 UP  13 15 UP  13 15 UP  port_3dio.toml
```

- 3DIO 端口覆盖全部 HRing（0~11）与 VRing（12~27），保证 top die 任意 AIC/COC 都能就近找到 3DIO 进入 bottom die。
- `dualRingRRFlag true`：双环轮询（RR），3DIO 在两条环之间均分流量。

### 7.2 top die 侧 3DIO 配置

Top die 目录下同样存在 `mux3dio.cfg`，`p_3dio_port_cnt 1`，说明每颗 top die 通过 3DIO 与 bottom die 对接。Top die 的 AIC/COC 无 ConnectDev 直连 3DIO（其 NoC 只有 2 个 HRing），跨 die 访问通过 DAW 地址映射 + 3DIO 端口完成（模型 `connectDevice(..., is_cross_die=true)` 创建跨 die bridge）。

真实 `parameter_AI_top/ring_cfg/manyring.csv`（`docs/top_ring_cfg/ring_cfg/`）确认 top die 环上没有任何 3DIO `ConnectDev`，也没有 `port_3dio.toml`。`bottom_daw.cfg` 的 `3Dio_link_connect` 把每条链路的 top 端写成 `coalesceBufId = tgtIo`（0~7）、`coalesceBufIoPortId 0`，即 top 端落在 coalesce buffer 上，而不是 top 环上的一个设备端口。coalesce buffer g 是否就是 `portIdGroup g` 的 COC 端口对，ring_cfg 中没有直接证据。`topology.md` 2.3 节的 `3Dio_daw_entry (8, 0x50 ... 0x57)` 出自 `parameter_AI_top/daw.cfg`，这些端口号落在 `devTypeByPort` 的 COC 区间，但 manyring.csv 中没有对应的 ConnectDev。

### 7.3 跨 die 访问路径

- **Top die AIC/COC 访问 HBM**：AIC(HRing) → 3DIO(bottom die) → HA(VRing) → HBM。
- **Top die 与相邻 top die 通信**：通过 bottom die 的 D2D/D2U SLLC 与 3DIO 中转。
- 模型 `generateVringDetourRouter` 注释明确：每颗 top die 有 16 个 3DIO 挂在 VRing 上（`16 3DIO on Vring per top die`）。

---

## 8. 多芯片互联（2 芯片）

`env_cfg.py`（top 与 bottom 目录均有）定义多 die/多芯片扩展参数：

```python
parser.add_argument('--Chip_m_num', type=int, default=2)
parser.add_argument('--Chip_n_num', type=int, default=4)
parser.add_argument('--Die_num', type=int, default=2)
parser.add_argument('--Server_num', type=int, default=1)
parser.add_argument('--Topology_type', type=int, default=10)  # BcmAllDieNcSwitch
```

- `Topology_type=10`（BcmAllDieNcSwitch）：所有 die 级 NC 交换拓扑。
- `RDMA_channel_num = Chip_m_num * Chip_n_num * Die_num`（die 级 RDMA 通道）。
- `real_Serdes_bw = Serdes_bw/16`（10 型拓扑每个 die 分到 1/16 带宽）。

**`8p_fullmesh.csv`**（top 与 bottom 相同）：8 点全互联矩阵，每行格式：
`srcRank, srcChip, srcDie, srcPort, tgtRank, tgtChip, tgtDie, tgtPort`，覆盖 2 芯片 × 4 die 的 8 个节点两两互联。

**`p2p_link_table.csv`**（top 与 bottom 相同）：chip0 与 chip1 之间的 18 条点对点链路：

```csv
# srcRankId,srcChipId,srcPortId,srcChipType, tgtRankId,tgtChipId,tgtPortIdx,tgtChipType
0,0,0,0, 0,1,0,0
0,0,1,0, 0,1,1,0
...
0,0,17,0, 0,1,17,0
```

即 chip0 端口 0~17 依次连接 chip1 端口 0~17。

---

## 9. 时钟与系统参数

### 9.1 Top die（`TopologyAndIDMap.cfg`）

| 参数 | 值 |
|---|---|
| noc_clk_frequency | 2.5 GHz |
| aic_clk_frequency | 1.5 GHz |
| aiv_clk_frequency | 1.5 GHz |
| hha_clk_frequency | 2.2 GHz |
| l2b_clk_frequency | 2.2 GHz |
| hbm_dmc_clk_frequency | 1.6 GHz |
| main_clk_period (system_setup) | 16 |
| hha_clk_period (system_setup) | 32 |
| dmc_clk_period (system_setup) | 15 |

### 9.2 Bottom die（`TopologyAndIDMap.cfg`）

| 参数 | 值 |
|---|---|
| noc_clk_frequency | 1.8 GHz |
| aic_clk_frequency | 1.4 GHz |
| aiv_clk_frequency | 1.4 GHz |
| hha_clk_frequency | 1.8 GHz |
| hbm_dmc_clk_frequency | 1.6 GHz |
| bailu_dmc_clk_frequency | 1.05 GHz |
| aic_to_ring_frequency_ratio | 1.0909 |

> 注：Bottom die 另有 `TopologyAndIDMap_IO.cfg`（IO die 视图），`main_clk_frequency 3.0`、`hha_to_ring_frequency_ratio 1.4`、`ai_flit_min_size 128`，用于 IO 侧（PCIe/RDMA/Network）建模。

---

## 附：关键文件清单

| 文件 | 用途 |
|---|---|
| `docs/top_ring_cfg/ring_cfg/` | `parameter_AI_top/ring_cfg/` 的仓库内副本（10 个文件，本文第 3、6.1 节据此核对） |
| `parameter_AI_top/ring_cfg/manyring.csv` | Top die 环/设备/端口组配置 |
| `parameter_AI_top/ring_cfg/Network_parameter{0,1}.csv` | Top die 环拓扑（21 CS） |
| `parameter_AI_top/ring_cfg/port_{aic,coc}.toml` | Top die 端口参数 |
| `parameter_AI_top/TopologyAndIDMap.cfg` | Top die 系统配置 |
| `parameter_AI_bottom/ring_cfg/manyring.csv` | Bottom die 环/ConnectPoint/ConnectDev 配置 |
| `parameter_AI_bottom/ring_cfg/Network_parameter{0..27}.csv` | Bottom die 28 个环拓扑 |
| `parameter_AI_bottom/ring_cfg/port_{ha,ha_special_routing,sllc_d2d,sllc_d2u,3dio,ChangeRing_cc,ChangeRing_cw}.toml` | Bottom die 端口参数 |
| `parameter_AI_bottom/ring_cfg/nixbar_*.toml` | 交叉开关配置 |
| `parameter_AI_{top,bottom}/mux3dio.cfg` | 3DIO 复用器参数 |
| `parameter_AI_{top,bottom}/{8p_fullmesh.csv,p2p_link_table.csv}` | 多芯片互联 |
| `parameter_AI_{top,bottom}/env_cfg.py` | 多 die/多芯片场景生成脚本 |
