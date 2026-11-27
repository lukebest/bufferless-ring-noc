# DV200（Hi195x / Hi198x）ESL 模型带宽规格

> 本文整理自对 `export_dv200_12top_2bot` 参考工程的代码与配置核对，覆盖单 AICore 到 COC / L2Buffer / HBM 的读写路径、Top/Bottom die NoC、COC、3DIO、HA、L2Buffer、HBM 的绝对带宽、总线位宽与频率。
>
> 计算基准：`1 flit = 512 bit = 64 B`；`BW = 位宽/8 × 频率 × 子通道数`；GB/s 为十进制 `10^9 B/s`。

---

## 0. 结论摘要

| 模块/接口 | 位宽 | 频率 | 单链路/单 plane | 通道聚合（REQ/RSP/SNP/DAT） | 单向合计 |
|---|---:|---:|---:|---:|---:|
| Top die NoC 单 ring | 512 bit | 2.5 GHz | 160.0 GB/s | 160 / 320 / 160 / 320 | **960.0 GB/s** |
| Bottom die NoC 单 ring | 512 bit | 1.8 GHz | 115.2 GB/s | 115.2 / 230.4 / 115.2 / 230.4 | **691.2 GB/s** |
| AIC 单 port | 512 bit | 1.5 GHz | 96.0 GB/s | 96 / 192 / 96 / 192 | **576.0 GB/s** |
| AIC 单核（2 port） | 512 bit | 1.5 GHz | — | 192 / 384 / 192 / 384 | **1152.0 GB/s** |
| COC 单 ring port | 512 bit | 2.5 GHz | 160.0 GB/s | 160 / 320 / 160 / 320 | **960.0 GB/s** |
| COC IO port / 下行 | 512 bit | 2.5 GHz | 160.0 GB/s | 155（限流）/ 320 / 160 / 320 | **955.0 GB/s** |
| 3DIO 顶侧 port | 512 bit | 2.5 GHz | 160.0 GB/s | 160 / 320 / 160 / 320 | **960.0 GB/s** |
| 3DIO 底侧单 port | 512 bit | 1.8 GHz | 115.2 GB/s | 115.2 / 230.4 / 115.2 / 230.4 | **691.2 GB/s** |
| 单个 3DIO 模块（1 顶 + 2 底） | 512 bit | 2.5 / 1.8 GHz | — | — | **960.0 GB/s/方向（顶侧受限）** |
| HA ring port | 512 bit | 1.8 GHz | 115.2 GB/s | 115.2 / 230.4 / 115.2 / 230.4 | **691.2 GB/s** |
| L2Buffer 读/写总线 | 512 bit | 1.8 GHz | 115.2 GB/s | 读 230.4 / 写 230.4（2 bank group） | **230.4 + 230.4 GB/s** |
| HBM 单 32-bit pseudo-channel | 32 bit | 9.6 Gbps | 38.4 GB/s | 读 38.4 / 写 38.4（共享） | **38.4 GB/s** |
| HBM 单 HHA（2 通道） | 2×32 bit | 9.6 Gbps | 38.4 GB/s | 读 76.8 / 写 76.8（共享） | **76.8 GB/s** |

关键结论：

- **单 AICore 读有效约 96 GB/s，写约 192 GB/s**（AIC 读 flit 计数加倍）。
- **单 COC 下行读 REQ 限流 155 GB/s**（62 B/cycle × 2.5 GHz）。
- **单 3DIO 模块跨 die 有效 960 GB/s/方向**（顶侧 960，底侧 2×691.2=1382.4）。
- **单 HA ring 口 691.2 GB/s/方向，但内存侧只有 76.8 GB/s 读 + 76.8 GB/s 写，且读写共享。**
- **单 HBM 32-bit 通道 38.4 GB/s，读写共享，不能相加。**

---

## 1. 计算口径与证据分级

### 1.1 位宽与频率口径

- CHI/NoC 链路宽度：`SOC_DATA_BUS_WIDTH = 512 bit = 64 B`。
- NoC/3DIO 配置中没有直接写 ring flit 位宽；512 bit 由 `SOC_DATA_BUS_WIDTH`、COC `p_bus_size_in_bit=512`、HHA `p_chi_data_width_noc_0/1=512`、L2Buf `bus_width=512`、AIC `Cube_bus_size/Ring_bus_size=512` 交叉确认。
- `ai_flit_min_size=128`（bottom）/`64`（top）是事务最小粒度，不是链路位宽。
- `MAX_BUS_SIZE_IN_WORD=0x40` 是 CHI DAT 消息最大容量（64×32 bit = 256 B），也不是链路位宽。
- `bank_frequency_ratio=3` 是同一 bank 的再调度间隔（约 3 个 L2 cycle），不是 bank 3 倍频。
- HBM 为半双工 DQ 总线，读带宽与写带宽共享，不能相加。

### 1.2 raw / DAT-only / CHI encoded 三种口径

同一端口存在三种常见口径，本文主表使用 **raw 6-plane 链路占用带宽**：

1. **raw 6-plane**：`64 B × 频率 × 6`，REQ1 + RSP2 + SNP1 + DAT2 的 512-bit slot 全部占满。用于“链路/端口带宽”。
2. **DAT-only**：`64 B × 频率 × 2`，只算两个 DAT 子通道。3DIO 文档中常见的 320 GB/s 属于这一口径，不是 3DIO 总带宽。
3. **CHI encoded**：按实际 CHI flit 有效字节 `REQ 17 B / RSP 7.8 B / SNP 17 B / DAT 64 B` 计算。REQ/RSP/SNP 的 64 B slot 中有大量 header/padding，encoded 值明显低于 raw；DAT 基本等于 raw。

### 1.3 已更正/易混项

| 易混项 | 错误/旧口径 | 本文采用 | 原因 |
|---|---|---|---|
| HHA→DMC | 256 bit × 1.6 GHz = 51.2 GB/s/DMC，2 个=102.4 GB/s | **38.4 GB/s/DMC，2 个=76.8 GB/s** | 模型按 `DMC_RATE × DMC_DATA_BUS_BITS / WCK2DFI_RATIO / PAM_RATIO / 16 = 9600×256/4/1/16 = 38.4 GB/s`，与 DRAM 32 bit×9.6 Gbps=38.4 一致；1.6 GHz 是 SoC 侧 DMC 时钟域，不能直接乘 256 bit 当可持续数据率 |
| 单个 3DIO | 691.2 GB/s/方向（按单底侧口） | **960 GB/s/方向（模块 1 顶 + 2 底，顶侧受限）** | `3Dio.cpp:230-241`：`bottomDiePortNumPer3Dio=96/48=2`，`topDiePortNumPer3Dio=8/8=1` |
| Bottom die HA 数 | 96 | **94 个 active HHA（96 个 ring 口，2 个 PG/unused）** | `daw.cfg` HHA 188 全局，`188/2=94`；`0x254/0x255` 不在 DAW 表 |
| L2Buffer CHI 端口 | 4 | **5（1 基础 + 4 direct-link）** | `direct_link_hha_l2=true` 且 `l2_bufferless_en=true` 时 `s_chiPortCnt=1+4` |
| COC 下行 REQ | 310 GB/s（REQ+SNP 各 155） | **155 GB/s（当前路径）** | `p_top_use_snp_channel_for_req=true`，但 `getCoalesceBufferChannel()` 仅绑定未被调用；只有未来启用 SNP-for-REQ 分流才是 310 |
| L2 读/写 | 115.2 GB/s（单 512-bit 总线） | **230.4 / 230.4 GB/s（2 bank group）**；保守口径 115.2 / 115.2 | `schdSram()` 每 group 每 cycle 可发 1 读 + 1 写；2 group=2 flit/cycle/方向 |
| COC RSP | 320 GB/s/ring port | **入口 320；COC 发送 160** | `p_is_ring_port_rsp_single_subchnl=true`，COC 向 ring 发送 RSP 只用 1 个 RSP 子通道 |

---

## 2. 频率与位宽基础表

| 模块/接口 | 位宽 | 频率 | 单链路/单 plane | 来源 |
|---|---:|---:|---:|---|
| Top die NoC ring | 512 bit | 2.5 GHz | 160.0 GB/s | `parameter_AI_top/TopologyAndIDMap.cfg` |
| Bottom die NoC ring | 512 bit | 1.8 GHz | 115.2 GB/s | `parameter_AI_bottom/TopologyAndIDMap.cfg` |
| AIC CHI port | 512 bit | 1.5 GHz | 96.0 GB/s | `aic_chi_wrap.csv` |
| COC port | 512 bit | 2.5 GHz | 160.0 GB/s | `coalesce_buffer.cfg` |
| 3DIO 顶侧/内部 | 512 bit | 2.5 GHz | 160.0 GB/s | `3Dio.cfg` |
| 3DIO 底侧 | 512 bit | 1.8 GHz | 115.2 GB/s | bottom NoC 1.8 GHz |
| HHA ring port | 512 bit | 1.8 GHz | 115.2 GB/s | `hha.conf` |
| L2Buffer 数据通路 | 512 bit | 1.8 GHz | 115.2 GB/s | `L2Buf.csv` |
| HHA→DMC | 256 bit | DFI 1.2 GHz（9.6 Gbps，WCK2DFI=4） | 38.4 GB/s | `hbm3_9600M.ini` + `IniReader.cpp` |
| HBM 单 pseudo-channel | 32 bit | 9.6 Gbps（4.8 GHz DDR） | 38.4 GB/s | `hbm3_9600M.ini` |

---

## 3. 单 AICore 到 COC / L2Buffer / HBM 的路径带宽

### 3.1 路径

```text
AIC (CA ×2)
  → AIC NI
  → Top Ring
  → COC
  → COC IO port
  → 3DIO (1 顶 + 2 底)
  → Bottom Ring
  → HA NI
  → HHA
  → L2Buffer (HHA direct-link)
  → DMC
  → HBM
```

AIC 不直连 COC：`AIC → top ring → COC`；COC miss 后 `COC → 3DIO → bottom ring → HA → L2 → DMC → HBM`。

### 3.2 各跳链路能力

下表是链路/端口能力，不是单核实际能产生的流量；单核实际受 AIC 自身限制更大。

| 路径节点 | 位宽/频率 | REQ | RSP | SNP | DAT | 单向合计 |
|---|---:|---:|---:|---:|---:|---:|
| AIC 单核（2 个 CHI port） | 512b/1.5G | 192.0 | 384.0 | 192.0 | 384.0 | 1152.0 |
| Top ring 单 ring | 512b/2.5G | 160.0 | 320.0 | 160.0 | 320.0 | 960.0 |
| Top ring 2 ring 合计 | 512b/2.5G | 320.0 | 640.0 | 320.0 | 640.0 | 1920.0 |
| COC 单 ring port | 512b/2.5G | 160.0 | 320.0 | 160.0 | 320.0 | 960.0 |
| COC 2 个 ring port 合计 | 512b/2.5G | 320.0 | 640.0 | 320.0 | 640.0 | 1920.0 |
| COC IO port/下行 | 512b/2.5G | **155.0** | 320.0 | 160.0 | 320.0 | 955.0 |
| 3DIO 顶侧 port | 512b/2.5G | 160.0 | 320.0 | 160.0 | 320.0 | 960.0 |
| 3DIO 底侧单 port | 512b/1.8G | 115.2 | 230.4 | 115.2 | 230.4 | 691.2 |
| Bottom ring 单 ring | 512b/1.8G | 115.2 | 230.4 | 115.2 | 230.4 | 691.2 |
| HA ring port | 512b/1.8G | 115.2 | 230.4 | 115.2 | 230.4 | 691.2 |
| L2 读/写总线 | 512b/1.8G | — | — | — | 读 230.4 / 写 230.4 | 230.4 读+写 |
| HBM 单 32b 通道 | 32b/9.6Gbps | — | — | — | 读 38.4 / 写 38.4 | 38.4 共享 |

### 3.3 单核读写有效带宽

AIC 读数据存在 flit 计数加倍：

- **读**：64 B 数据消耗 2 个 64 B flit，单 port 有效载荷约 `96 / 2 = 48 GB/s`；单核 2 port 约 **96 GB/s**。
- **写**：64 B 数据消耗 1 个 flit，单 port **96 GB/s**；单核 2 port 约 **192 GB/s**。

这是模型 AIC 读 flit 计数口径，不是链路位宽变化。依据：`SMMU/src/TChiCaReqTxn.cpp` 读写 flit 计数公式及 `ai_flit_min_size=64`。

### 3.4 单核路径瓶颈

| 位置 | 单方向有效带宽 | 说明 |
|---|---:|---|
| 单 AIC 读 | **96 GB/s**（2 port 合计，有效载荷） | AIC 读 flit 计数加倍，raw 192 |
| 单 AIC 写 | **192 GB/s**（2 port 合计） | 64 B/1 flit |
| 单 COC 下行读 REQ | **155 GB/s** | 62 B/cycle × 2.5 GHz |
| 单 3DIO 模块 | **960 GB/s/方向** | 顶侧受限；底侧 1382.4 |
| 单 HA ring 口 | **691.2 GB/s/方向** | 512 bit × 1.8 GHz × 6 |
| 单 HA 内存侧 | **76.8 GB/s 读 + 76.8 GB/s 写，共享** | 2×32 bit × 9.6 Gbps |
| 单 L2 读/写 | **230.4 / 230.4 GB/s**；混合 ≤307.2 | 2 bank group |
| 单 HBM pseudo-channel | **38.4 GB/s 读 + 38.4 GB/s 写，共享** | 32 bit × 9.6 Gbps |

因此：

- 单 AICore 读自身上限约 96 GB/s，写约 192 GB/s。
- 若读全部 miss 到同一个 HBM 32-bit 通道，则被 HBM 的 38.4 GB/s 限制；落到同一 HA 的 2 个通道则是 76.8 GB/s。
- 多核汇聚时，单个 COC 的下行读 REQ 只有 155 GB/s，单个 HA 的内存侧只有 76.8 GB/s，是最容易先饱和的两个点。
- NoC 本身（top ring 960 GB/s/ring、bottom ring 691.2 GB/s/ring）远高于单 COC/HA 的端口能力，通常不是单核路径的瓶颈。

---

## 4. Top die NoC 各通道单向链路带宽

Top die：`ring_cnt=2`，`Hring_cnt=2`，`sub_channel_cnt = REQ 1 / RSP 2 / SNP 1 / DAT 2`，ring 频率 2.5 GHz，512-bit。

| 口径 | REQ | RSP | SNP | DAT | 单向合计 |
|---|---:|---:|---:|---:|---:|
| 单子通道/单链路 | 160.0 | 160.0 | 160.0 | 160.0 | 640.0 |
| 单 ring 的通道聚合 | 160.0 | 320.0 | 160.0 | 320.0 | **960.0** |
| Top die 2 个 ring 合计 | 320.0 | 640.0 | 320.0 | 640.0 | **1920.0** |

- 每个 ring 单向总带宽：`512/8 B × 2.5 GHz × 6 个子通道 = 960 GB/s`。
- 双向为 2×：单 ring 1920 GB/s，top die 2 ring 3840 GB/s。
- Top die 有 20 个 AIC ring 口、16 个 COC ring 口（8 个 COC × 2 port）。

依据：`parameter_AI_top/ring_cfg/manyring.csv`、`parameter_AI_top/TopologyAndIDMap.cfg`。

---

## 5. Bottom die NoC 各通道单向链路带宽

Bottom die：28 个 ring（12 H + 16 V），`sub_channel_cnt = 1/2/1/2`，1.8 GHz，512-bit。

| 口径 | REQ | RSP | SNP | DAT | 单向合计 |
|---|---:|---:|---:|---:|---:|
| 单子通道/单链路 | 115.2 | 115.2 | 115.2 | 115.2 | 460.8 |
| 单 ring 的通道聚合 | 115.2 | 230.4 | 115.2 | 230.4 | **691.2** |
| 28 个 ring 合计 | 3225.6 | 6451.2 | 3225.6 | 6451.2 | **19353.6** |

- 单 ring 单向 691.2 GB/s，双向 1382.4 GB/s。
- 28 ring 全 die 合计约 **19.35 TB/s 单向**、38.7 TB/s 双向。
- 该“全 die 合计”是 28 个独立 ring 平面的求和，不代表任意单点能同时打满。
- Bottom die 挂载：94 个 active HHA（96 个 HA ring 口，2 个 PG/unused）、96 个 3DIO ring 口（48 个模块 ×2）、32 个 D2D_SLLC、16 个 D2U_SLLC、1 个 STARS。
- L2Buffer 不直接挂 ring；每个 HHA 通过 direct-link 连接 L2Buffer。

依据：`parameter_AI_bottom/ring_cfg/manyring.csv`、`parameter_AI_bottom/TopologyAndIDMap.cfg`、`parameter_AI_bottom/daw.cfg`。

---

## 6. 单个 COC 的入口、DAT、下行 REQ 与其他通道带宽

COC 配置：2.5 GHz、512-bit、`ring_port_cnt=2`、`io_port_cnt=1`、`cache_port_cnt=4`（逻辑）、`sub_channel_cnt=1,2,1,2`、`dat_flit_throughput=2`。

| 项目 | 位宽/频率 | REQ | RSP | SNP | DAT | 合计 |
|---|---:|---:|---:|---:|---:|---:|
| 单 ring port 链路能力 | 512b/2.5G | 160.0 | 320.0 | 160.0 | 320.0 | 960.0 |
| 单 ring port COC 实际 RSP 发送 | 512b/2.5G | 160.0 | **160.0** | 160.0 | 320.0 | 800.0 |
| 2 个 ring port 入口/端口能力 | 512b/2.5G | 320.0 | 640.0 | 320.0 | 640.0 | 1920.0 |
| IO port（下行） | 512b/2.5G | **155.0** | 320.0 | 160.0 | 320.0 | 955.0 |
| 4 个逻辑 cache port | 512b/2.5G | — | — | — | — | 仅逻辑端口；物理由 2 个 ring port 承载，不能按 4× 计 |

关键点：

1. **单 COC 物理端口只有 2 个 ring port + 1 个 IO port**。`p_cache_port_cnt=4` 是逻辑 cache 端口，`CoalesceBuf::initial()` 只创建 RING_PORT 和 IO_PORT；top die 32 个 cache 端点通过 DAW 映射到 8 个 COC 的 ring port，不能按 4 条独立 512-bit 链路乘 4。
2. **DAT**：`p_dat_flit_throughput=2`，即每 port 每 cycle 最多 2 个 DAT flit，`2 × 64 B × 2.5 GHz = 320 GB/s`。2 个 ring port 端口能力合计 640 GB/s。
3. **下行 REQ**：`p_coalesce_buffer_rd_txreq_limit_en=1`，`62 B/cycle`，`62 × 2.5 GHz = 155 GB/s`，且只作用于 3DIO port。阈值 4096 B 是累积字节阈值，长期速率仍是 62 B/cycle。
4. **RSP**：`p_is_ring_port_rsp_single_subchnl=true`，COC 向 ring 发送 RSP 时只使用 1 个 RSP 子通道，所以实际 RSP 发送是 160 GB/s/ring port；但 ring 链路本身有 2 个 RSP 子通道，入口接收能力仍是 320 GB/s/ring port。
5. **SNP/REQ**：各 1 个子通道，160 GB/s/port。
6. `p_bus_size_in_bit=512`、`p_bus_size_ratio=1`，没有额外位宽缩减。
7. `p_top_use_snp_channel_for_req=true` / `p_bottom_use_snp_channel_for_req=true` 理论上可让 SNP 通道分担 REQ，合计 310 GB/s；但当前 12top 路径中 `getCoalesceBufferChannel()` 只被绑定、未被调用，实际仍按 **155 GB/s** 计。若后续启用 SNP-for-REQ 分流，才按 310 GB/s。

依据：`parameter_AI_top/coalesce_buffer.cfg`、`CoalesceBuf.cpp`、`CoalesceBufLockTable.cpp`、`Utility/TDaw.cpp`。

---

## 7. 单个 3DIO 各方向带宽

### 7.1 端口结构

`3DIO/src/3Dio.cpp:230-241`：

```text
bottomDiePortNumPer3Dio = 96/48 = 2
topDiePortNumPer3Dio    = 8/8  = 1
m_3DioPortNum = 2 + 1 = 3
```

每个 3DIO 模块有 **1 个 top port + 2 个 bottom port**，代码注释写明 “all src ports map to all tgt ports”。

### 7.2 带宽表

| 3DIO 口径 | 位宽/频率 | REQ | RSP | SNP | DAT | 单向合计 |
|---|---:|---:|---:|---:|---:|---:|
| 顶侧 1 个 port | 512b/2.5G | 160.0 | 320.0 | 160.0 | 320.0 | **960.0** |
| 底侧单个 port | 512b/1.8G | 115.2 | 230.4 | 115.2 | 230.4 | **691.2** |
| 底侧 2 个 port 合计 | 2×512b/1.8G | 230.4 | 460.8 | 230.4 | 460.8 | **1382.4** |
| 单模块跨 die 有效/方向 | — | — | — | — | — | **960.0** |

- top→bottom：顶侧只能进 960，底侧有 1382.4 的出口能力，**有效 960 GB/s/方向**。
- bottom→top：底侧可进 1382.4，顶侧只能出 960，**有效仍是 960 GB/s/方向**。
- 只有“单个 bottom port / 单条底侧链路”才是 691.2 GB/s/方向；**单个 3DIO 模块不是 691.2**。
- 双向为 2×：模块顶侧 1920、底侧 2764.8 GB/s。
- DAT-only 口径：顶侧 320、底侧单 port 230.4、底侧 2 port 460.8、模块有效 320 GB/s/方向。
- 3DIO 配置没有位宽参数，512-bit 为推断值；其 TX buffer 深度只有 2，峰值突发吸收能力很小。

依据：`parameter_base/3Dio.cfg`、`3DIO/src/3Dio.cpp`、`SoC_MP_1982/src/SoC_MD.cpp:929-948`、bottom `manyring.csv`。

---

## 8. 单个 HA 入口与各方向各通道带宽

HHA：1.8 GHz、512-bit、`sub_port_cnt_list=1,2,1,2`；每 HHA 1 个 ring CHI port + direct-link L2 ports；DMC 256-bit，2 个 DMC/HHA。

| 接口/方向 | 位宽 | 频率 | REQ | RSP | SNP | DAT | 合计 |
|---|---:|---:|---:|---:|---:|---:|---:|
| HA ring 口，单方向 | 512 bit | 1.8 GHz | 115.2 | 230.4 | 115.2 | 230.4 | **691.2** |
| HA ring 口，双向 | 512 bit | 1.8 GHz | 115.2 | 230.4 | 115.2 | 230.4 | 691.2 每方向 |
| HA → DMC（2 个） | 256 bit | DFI 1.2 GHz | — | — | — | — | **76.8** |
| HA → HBM pins（2×32b） | 32 bit | 9.6 Gbps | — | — | — | — | **76.8** |

关键点：

1. **单 HA ring 入口/出口**：`512/8 × 1.8 × (1+2+1+2) = 691.2 GB/s` 每方向。REQ 115.2、RSP 230.4、SNP 115.2、DAT 230.4。
2. 每个 HA 在 bottom ring 上有两个 ring 挂载点（如 ring 12/13），但设备侧仍是一个 512-bit CHI ring port（`m_chiPortCntPerHha` 中 ring port 数为 1），**不能按 2× 计**；双挂载用于冗余/负载均衡。
3. **内存侧**：2 个 DMC，每 DMC 38.4 GB/s，合计 **76.8 GB/s**。  
   模型公式：`DMC_RATE × DMC_DATA_BUS_BITS / WCK2DFI_RATIO / PAM_RATIO / 16 = 9600×256/4/1/16 = 38.4 GB/s`，与 DRAM `9600×32/8=38.4` 一致。  
   `256 bit × 1.6 GHz = 51.2 GB/s/DMC` 是朴素乘积，不是模型可持续数据率；1.6 GHz 是 SoC 侧 DMC 时钟域。
4. 单 HA 读/写各 76.8 GB/s，但 HBM 半双工，读写合计不超过 76.8 GB/s。
5. `p_txdat_limit_byte_per_cycle=44`，2 个 DAT 子通道 → `44 × 2 × 1.8 = 158.4 GB/s`，高于内存侧 76.8，不是主瓶颈。
6. `p_max_memory_bandwidth=134` 是 MPAM 限流上限，不是物理带宽。
7. Bottom die 实际 active HHA 为 **94 个**（全局 188 个，`188/2=94`）；`manyring.csv` 的 96 个 HA ring 口中 `0x254/0x255` 未在 DAW 启用。单 HA 带宽不受影响。

依据：`parameter_AI_bottom/hha.conf`、`MATA/hha_common.cpp`、`parameter_AI_bottom/ring_cfg/manyring.csv`、`parameter_base/HBM/hbm3_9600M.ini`、`HBM_121/DDR_MST/IniReader.cpp:1981-1984`。

---

## 9. 单个 L2Buffer 读写总线带宽

L2Buffer：`bus_width=512`、`bank_log_size=6`（64 B/bank）、8 bank、2 bank group、`bank_frequency_ratio=3`、1.8 GHz。

| 口径 | 位宽 | 频率 | 读 | 写 | 说明 |
|---|---:|---:|---:|---:|---|
| 单条 512-bit 数据通路 | 512 bit | 1.8 GHz | 115.2 | 115.2 | 文档单口口径 |
| 2 个 bank group 并行 | 2×512 bit | 1.8 GHz | **230.4** | **230.4** | 每组每 cycle 最多 1 读 + 1 写 |
| bank 阵列总上限 | 8 bank×64 B，每 bank 3 cycle 一次 | 1.8 GHz | 307.2（读+写合计） | 307.2（读+写合计） | `checkBankConflict` 限制同一 bank 3 cycle 内复用 |

推荐口径：

- **L2 读总线：230.4 GB/s**；**写总线：230.4 GB/s**（2 个 bank group 并行）。
- 若按“单条 512-bit 总线”保守口径，则是 **读 115.2 + 写 115.2 GB/s**。
- 读写混合时受 bank 阵列限制，合计不超过 **307.2 GB/s**。
- **每个 L2Buffer 有 5 个 CHI 端口**：`s_chiPortCnt = l2BufNumPerPort + 4 = 1 + 4 = 5`（1 基础口 + 4 direct-link 口）。bufferless 模式下每通道只使用 subport 0，不能按 5×115.2 计算外部带宽。
- Bottom die 有 94 个 L2Buffer，全局 188 个；每个 HHA 对应 1 个 L2Buffer。

依据：`parameter_AI_bottom/L2Buf.csv`、`L2Buffer/src/TL2Config.cpp`、`L2Buffer/src/TL2Buf.cpp`（`schdSram`、`checkBankConflict`、`txHaDat`）、`docs/dv200_external_impl/07_l2buffer.md`。

---

## 10. 单个 HBM 读带宽与写带宽

HBM 配置：`JEDEC_DATA_BUS_BITS=32`、`DMC_RATE=9600`、`NUM_CHANS=1`（每个 LPINTF），每个 HHA 有 2 个 LPINTF；`DMC_DATA_BUS_BITS=256`、`WCK2DFI_RATIO=4`、`PAM_RATIO=1`。

| 口径 | 位宽 | 速率/频率 | 读 | 写 | 备注 |
|---|---:|---:|---:|---:|---|
| 单 32-bit pseudo-channel | 32 bit | 9.6 Gbps | **38.4** | **38.4** | 半双工，读写共享，R+W ≤ 38.4 |
| 单 64-bit HBM channel | 64 bit | 9.6 Gbps | 76.8 | 76.8 | 2 个 pseudo-channel |
| 单 HHA（2×32-bit） | 64 bit | 9.6 Gbps | **76.8** | **76.8** | 2 个 LPINTF |
| 单 DMC（有效） | 256 bit | DFI 1.2 GHz（9.6 Gbps / WCK2DFI=4） | 38.4 | 38.4 | 2 个 DMC/HHA=76.8 |
| 单 HBM3E stack | 1024 bit | 9.6 Gbps | **1228.8** | **1228.8** | 16 channel×64 bit / 32 pseudo-channel |

推荐口径：

- 若“单个 HBM”指**一个 32-bit HBM3E pseudo-channel**：读 38.4 GB/s、写 38.4 GB/s，但读写共享同一 DQ，不能相加。
- 若指**一个 HHA 的 2 个通道**：读 76.8 GB/s、写 76.8 GB/s，同样共享。
- 若指**一颗 HBM3E stack（32 pseudo-channel）**：1.2288 TB/s 读、1.2288 TB/s 写。
- DMC 有效带宽与 DRAM pin 侧一致，都是 38.4 GB/s/通道；`256 bit × 1.6 GHz = 51.2 GB/s` 和 `307.2 GB/s` 都不是可持续 DRAM 带宽。
- `p_max_memory_bandwidth=134` 不是物理值。

依据：`parameter_base/HBM/hbmsystem.ini`、`hbm3_9600M.ini`、`HBM_121/src/LPSystemTop.cpp`、`HBM_121/DDR_MST/MemorySystemTop.cpp`、`HBM_121/DDR_MST/IniReader.cpp`、`SoC_MP_1982/src/SoC.cpp`。

---

## 11. raw / DAT-only / CHI encoded 对照表

| 端口 | 位宽/频率 | raw 6-plane 单向 | DAT-only 单向 | CHI 有效载荷单向 |
|---|---:|---:|---:|---:|
| Top ring port | 512b/2.5G | **960.0** | 320.0 | 444.0 |
| Bottom ring port | 512b/1.8G | **691.2** | 230.4 | 319.68 |
| 3DIO 顶侧 port | 512b/2.5G | **960.0** | 320.0 | 444.0 |
| 3DIO 底侧 port | 512b/1.8G | **691.2** | 230.4 | 319.68 |
| HA ring port | 512b/1.8G | **691.2** | 230.4 | 319.68 |
| COC ring port | 512b/2.5G | **960.0** | 320.0 | 444.0（RSP 单子通道发送时 424.5） |
| COC IO port | 512b/2.5G | **960.0** | 320.0 | 444.0；REQ 限流 155.0 |

说明：

1. **raw 6-plane**：`64 B × 频率 × 6`，REQ1 + RSP2 + SNP1 + DAT2 的 512-bit slot 全部占满。这是“链路带宽/端口带宽”的通常口径，也是本文主表用的口径。
2. **DAT-only**：`64 B × 频率 × 2`，只算 DAT 两个子通道；3DIO 文档里常见的 320 GB/s 就是这一口径，不是 3DIO 总带宽。
3. **CHI 有效载荷**：按 `CHI_REQ_FLIT_BYTE=17`、`CHI_RSP_FLIT_BYTE=7.8`、`CHI_SNP_FLIT_BYTE=17`、`CHI_DAT_FLIT_BYTE=64` 计算。REQ/RSP/SNP 的 64 B slot 中大部分是 header/padding，所以 encoded 值明显低于 raw；DAT 的 64 B 基本是有效数据，encoded 与 raw 相同。
4. **COC 下行 REQ 155**：REQ 通道的 62 B/cycle token bucket；`p_top_use_snp_channel_for_req=true` 理论上可让 SNP 通道再承担一份请求、合计 310 GB/s，但当前 12top 路径中 `getCoalesceBufferChannel()` 只被绑定、未被调用，所以实际仍按 **155 GB/s** 计。
5. **L2**：代码按 2 个 bank group 并行可发 2 个 64 B flit/cycle，读 230.4、写 230.4；若按“单条 512-bit 总线”保守口径，则是读 115.2、写 115.2。bank 阵列读写合计上限约 307.2 GB/s。

---

## 12. 瓶颈汇总

| 位置 | 单方向有效带宽 | 说明 |
|---|---:|---|
| 单 AIC 读 | **96 GB/s**（2 port 合计，有效载荷） | AIC 读 flit 计数加倍，raw 192 |
| 单 AIC 写 | **192 GB/s**（2 port 合计） | 64 B/1 flit |
| 单 COC 下行读 REQ | **155 GB/s** | 62 B/cycle × 2.5 GHz |
| 单 COC DAT | **320 GB/s/ring port**，2 port 640 | `dat_flit_throughput=2` |
| 单 3DIO 模块 | **960 GB/s/方向** | 顶侧 960，底侧 2×691.2=1382.4 |
| 单 HA ring 口 | **691.2 GB/s/方向** | 512 bit × 1.8 GHz × 6 |
| 单 HA 内存侧 | **76.8 GB/s 读 + 76.8 GB/s 写，共享** | 2×32 bit × 9.6 Gbps |
| 单 L2 读/写 | **230.4 / 230.4 GB/s**；混合 ≤307.2 | 2 bank group |
| 单 HBM pseudo-channel | **38.4 GB/s 读 + 38.4 GB/s 写，共享** | 32 bit × 9.6 Gbps |

系统含义：

- 单 AICore 读自身上限约 96 GB/s，写约 192 GB/s；若读全部 miss 到同一个 HBM 32-bit 通道，则被 HBM 的 38.4 GB/s 限制；落到同一 HA 的 2 个通道则是 76.8 GB/s。
- 多核汇聚时，单个 COC 的下行读 REQ 只有 155 GB/s，单个 HA 的内存侧只有 76.8 GB/s，是最容易先饱和的两个点。
- NoC 本身（top ring 960 GB/s/ring、bottom ring 691.2 GB/s/ring）远高于单 COC/HA 的端口能力，通常不是单核路径的瓶颈。

---

## 13. 关键配置依据

### 13.1 频率/位宽

- `esl/TOP/top_Davinci/export_dv200_12top_2bot/parameter_AI_top/TopologyAndIDMap.cfg`
- `.../parameter_AI_bottom/TopologyAndIDMap.cfg`
- `esl/MODEL/chi_interface/include/sys_config.h`（`SOC_DATA_BUS_WIDTH=512`）
- `.../parameter_AI_top/aic_chi_wrap.csv`
- `.../parameter_AI_top/coalesce_buffer.cfg`
- `.../parameter_AI_bottom/L2Buf.csv`
- `.../parameter_AI_bottom/hha.conf`
- `.../parameter_base/3Dio.cfg`
- `.../parameter_base/HBM/hbmsystem.ini`
- `.../parameter_base/HBM/hbm3_9600M.ini`

### 13.2 代码

- `esl/MODEL/TOP_DIE/COALESCE_BUFFER/src/CoalesceBuf.cpp`
- `esl/MODEL/TOP_DIE/COALESCE_BUFFER/src/CoalesceBufLockTable.cpp`
- `esl/MODEL/3DIO/src/3Dio.cpp`（`initial()` 端口数、`sendChiFlit()` 每子通道 1 flit/cycle）
- `esl/MODEL/MATA/hha_common.cpp`（端口数、DMC 数、术语）
- `esl/MODEL/MATA/hha_core.cpp`（TX DAT、限流）
- `esl/MODEL/L2Buffer/src/TL2Config.cpp`（5 端口、512-bit 映射）
- `esl/MODEL/L2Buffer/src/TL2Buf.cpp`（`schdSram`、`checkBankConflict`、`txHaDat`）
- `esl/MODEL/HBM_121/DDR_MST/IniReader.cpp:1981-1984`（DMC/DRAM 带宽一致性）
- `esl/MODEL/HBM_121/DDR_MST/MemorySystemTop.cpp`
- `esl/MODEL/SoC_MP_1982/src/SoC.cpp`、`SoC_MD.cpp`
- `esl/MODEL/SMMU/src/TChiCaReqTxn.cpp`（AIC 读写 flit 计数）
- `esl/MODEL/Utility/TDaw.cpp`（COC 端口映射）

### 13.3 拓扑

- `.../parameter_AI_top/ring_cfg/manyring.csv`
- `.../parameter_AI_bottom/ring_cfg/manyring.csv`
- `.../parameter_AI_bottom/daw.cfg`
- `.../parameter_AI_top/daw.cfg`

---

## 14. 修订记录

| 项 | 旧值/旧口径 | 本文值 | 原因 |
|---|---|---|---|
| HHA→DMC | 51.2 GB/s/DMC，102.4 GB/s/HHA | **38.4 GB/s/DMC，76.8 GB/s/HHA** | `IniReader.cpp` 的 DMC 带宽公式与 DRAM 32-bit×9.6 Gbps 一致；256b×1.6 GHz 不是可持续数据率 |
| 单个 3DIO | 691.2 GB/s/方向 | **960 GB/s/方向（模块）** | 每模块 1 顶 + 2 底；顶侧 960，底侧 1382.4 |
| Bottom die HA 数 | 96 | **94 active（96 ring 口）** | `daw.cfg` 188 全局，`0x254/0x255` 未启用 |
| L2Buffer CHI 端口 | 4 | **5（1+4 direct-link）** | `direct_link_hha_l2=true` + `l2_bufferless_en=true` |
| COC 下行 REQ | 310 GB/s（REQ+SNP） | **155 GB/s（当前路径）** | `getCoalesceBufferChannel()` 仅绑定未调用 |
| L2 读/写 | 115.2 / 115.2 GB/s | **230.4 / 230.4 GB/s（2 bank group）**；保守 115.2 / 115.2 | 每 group 每 cycle 可发 1 读 + 1 写 |
| COC RSP | 320 GB/s/ring port | **入口 320；发送 160** | `p_is_ring_port_rsp_single_subchnl=true` |

---

## 15. 一句话答案

- **Top die NoC**：64 B/flit × 2.5 GHz = **160 GB/s per plane/方向**；DAT **320 GB/s**；raw 6-plane **960 GB/s/ring**；2 ring 合计 **1920 GB/s/方向**。
- **Bottom die NoC**：64 B/flit × 1.8 GHz = **115.2 GB/s per plane/方向**；DAT **230.4 GB/s**；raw 6-plane **691.2 GB/s/ring**；28 ring 合计 **19.35 TB/s/方向**。
- **COC**：8 个/top die，2 ring + 4 逻辑 cache + 1 IO；DAT **320 GB/s/ring port**；下行 REQ **155 GB/s/IO port**；RSP 发送 **160 GB/s/ring port**。
- **3DIO**：1 顶 + 2 底；顶侧 **960 GB/s/方向**，底侧单 port **691.2**、2 port **1382.4**；模块有效 **960 GB/s/方向**；DAT-only 顶侧 **320**、底侧 2 port **460.8**。
- **HA**：512-bit × 1.8 GHz × 6 = **691.2 GB/s/方向**；DAT **230.4**；内存侧 **76.8 GB/s 读 + 76.8 GB/s 写，共享**；TXDAT cap **158.4**。
- **L2Buffer**：单 512-bit 通路 **115.2 GB/s/方向**；2 bank group **230.4 读 + 230.4 写**；bank 阵列合计 **307.2 GB/s**。
- **HBM**：单 32-bit pseudo-channel **38.4 GB/s 读 + 38.4 GB/s 写，共享**；单 HHA 2 通道 **76.8 GB/s**；单 HBM3E stack **1.2288 TB/s**。
- **AIC**：单 port **96 GB/s/方向**；单核 2 port **192 GB/s**；读有效载荷约 **96 GB/s/核**，写约 **192 GB/s/核**。
