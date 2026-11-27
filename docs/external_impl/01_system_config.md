# 01 系统配置基线（export_dv200_12top_2bot）

> 本文是全文档集的**唯一硬件数值基准**。其他文档引用本文，不重复定义数值。
> 证据分级：**仓库事实**（给 `文件:行号`）、**实测**（12top 日志/报告）、**待确认**。

## 1. 工程与运行形态

| 项 | 值 | 依据 |
| --- | --- | --- |
| 工程根 | `esl/TOP/top_Davinci/export_dv200_12top_2bot/` | 目录 |
| chip 数 | 1 | `soc_mp.cfg` `number_of_chip 1` |
| 编译宏 | `USE_HBM_V121=1 MPAM_1981=1 USE_STARS_VENUS=1 USE_SUPER_CUBE=1` | `run.csh:6,28,58` |
| 模型 TOML | `num_die=14`、`num_aic=120`、`num_aiv=120`、`num_aicpu=0` | `etc/1981_model.toml`；`run.csh:76-77` |
| 顶层周期 | `soc_period=105`、`core_period=200`（STARS 模型参数，非频率） | `etc/1981_model.toml` |

## 2. Die 布局

```
number_of_die       14
die_type            1 0 0 0 0 0 0 1 0 0 0 0 0 0
main_clk_frequency  2.8
```

`die_type` 的权威解释来自枚举，而不是 cfg 行尾注释：

```cpp
enum class DIE_TYPE { AI_TOP_DIE, AI_BOTTOM_DIE, IO_DIE, UT_DIE, DIE_TYPE_NUM };
```

`chi_common.h:67-73` → **0 = AI_TOP_DIE，1 = AI_BOTTOM_DIE**。因此：

| Die | 类型 | 数量 |
| --- | --- | --- |
| die0, die7 | BOTTOM | 2 |
| die1-6, die8-13 | TOP | 12 |
| die14, die15 | IO（DAW/D2U 表引用） | 0（`number_of_die=14`，未实例化） |

> 注意：`soc_md.cfg` 行内注释 `#top, bottom, io` 按字面读会得到相反结论，`arch_doc/index_zh.html` §0.3 也因此写错。以枚举和 DAW 连线为准。

## 3. 节点清单与端口

### 3.1 每颗 TOP die（共 12 颗）

| 节点 | 数量 | 端口/说明 | 依据 |
| --- | --- | --- | --- |
| AIC | 10 | CA port `0x0-0x13`（20 个，2 port/核） | `TopologyAndIDMap.cfg:85,89`；`manyring.csv:7-27`；`SoC.cpp:103-110` |
| AIV | 10 | 与 AIC 同 port 列表 | `TopologyAndIDMap.cfg:88` |
| COC | 8 | ring port `0x40-0x4f`（16 个，2 port/实例）；IO port `0x50-0x57`（8 个，1 port/实例） | `manyring.csv:29-54`；`coalesce_buffer.cfg:9-13`；`daw.cfg:69-70` |
| Ring | 2 | 每 ring 21 CS；`ring_cnt 2 / Hring_cnt 2` | `manyring.csv:2-3` |
| 3DIO 逻辑链路 | 8 | 每 COC IO port 对一条链路；本地序号 0..7 | `parameter_AI_top/daw.cfg:166-182`；bottom 全局表 `:244-260` |
| L2Buf / HHA | 0 | top die 不例化（`hhaChiPortNum 1` 仅用于配置解析，无 HHA IP） | `SoC.cpp:95-278` 无 HHA/L2Buf 创建 |

每 top die 的 ring NI 数 = 20（AIC port）+ 16（COC ring port）= 36；12 颗共 432。

### 3.2 每颗 BOTTOM die（共 2 颗）

`parameter_AI_bottom/ring_cfg/manyring.csv`：

| 节点 | 数量 | 端口/说明 |
| --- | --- | --- |
| Ring | 28 | H ring 0-11（12 条）+ V ring 12-27（16 条）；840 CS |
| Ring NI | 434 | 193 个 8-UP ConnectDev（1x2 bridge，2 NI）+ 48 个 4-UP（1x1，1 NI）；`manyring.csv` |
| HA ring port | 96 | `0x200-0x25f` |
| **实际 HHA 实例** | **94** | 见 §3.4；`devCnt=188` 均分到 2 颗 bottom |
| **实际 L2Buf 实例** | **94** | 1 个 direct-link L2Buf / HHA |
| 3DIO ring port | 96 | `0x100-0x15f`；48 条链路 × 2 port |
| D2D_SLLC port | 32 | `0x00-0x1f`；28 条实际连线（配置只列 die0→die7 方向，按双向物理链路实现） |
| D2U_SLLC port | 16 | `0x20-0x2f`；20 条配置连线（每 bottom 10 条，指向未实例化的 die14/15），0 条有效 |
| STARS | 1 | `0x280` |
| ConnectDev 总数 | 241 | 96+96+32+16+1 |

每 bottom die 的 ConnectPoint = 192（96 cc + 96 cw）；RBRG NI ≈ 2304（每 ConnectPoint 12 个端点）。

### 3.3 全芯片合计

| 项 | 数量 |
| --- | --- |
| CS | 2184（top 12×42 = 504；bottom 2×840 = 1680） |
| Ring NI | 1300（top 432；bottom 868） |
| AIC / AIV | 120 / 120 |
| COC | 96（8×12），ring port 192，IO port 96 |
| HHA / L2Buf | 188 / 188 |
| DMC / HBM pseudo-channel | 376 |
| 3DIO | 96 条链路（48×2） |
| D2D / D2U | 28 / 0 条有效（D2U 另有 20 条配置指向未实例化 IO die） |
| 设备 port ID | top 240 CA + 192 COC ring；bottom 482（241×2） |

### 3.4 HHA/L2Buf 数量为什么是 188（不是 192）

- `parameter_AI_bottom/daw.cfg:41` HHA 条目 `devCnt=188`；`TDaw.cpp:1763-1776` 由 188 推出 `m_hhaIntlvAsymNum=47`，`domainNum=2` 时 `m_hhaIntlvSymBitNum=1`。
- `memDieNum=2` → 每 bottom `hhaCntPerDie = 188/2 = 94`；`TDaw.cpp:846-851` 的 `haId = asym*2 + localSymId + homeMemDie*94` 覆盖 0..187。
- 实测：`log/HALog` 376 个文件 = 188 HA × 2；`log/L2Log` 378 个文件 ≈ 188 L2Buf × 2 + 2 个 top 汇总；`log/HBMCLog` 752 = 376 DMC × 2；`log/CoalesceLog` 96、`log/3DioLog` 96。
- 容量按 tag 配置推导：512 set × 10 way × 256 B × 3 片 = 3,932,160 B（3.75 MiB）/HHA；188 个共 739,246,080 B（705 MiB）。`1981_model.toml` 的 `l2_size=720 MiB`（754,974,720 B）是 AIC/Davinci 模型参数，不作为 HHA 容量依据（A11）；`msd_interleave_way_cnt=376 = 188×2`。

> **异常 A1**：bottom `manyring.csv` 有 96 个 HA ConnectDev/die（合计 192），但实际 HHA/L2Buf 为 94/die（合计 188）。DAW HHA 端口表跳过 `0x254/0x255`；这两个 port 仍出现在 `portId_to_partition_map` 的 partition14 中，与 188 实例的映射关系**待确认**。表中 `0x702xx` 是 die7 侧端口（对 die0 是远端别名、对 die7 是本地端口），按全局 `haId` 取表（die0 用 0..93，die7 用 94..187）。实现时以 188 为设备数、96 为 ring 端口数，并按 `10` 的验收项校验路由是否触达未实例化端口。

## 4. 时钟域

| 域 | TOP die | BOTTOM die | 依据 |
| --- | --- | --- | --- |
| SoC main | 2.8 GHz | 2.8 GHz | `soc_md.cfg:20` |
| NoC / Ring | 2.5 GHz | 1.8 GHz | `TopologyAndIDMap.cfg:34`（top/bottom） |
| AIC / AIV | 1.5 / 1.5 GHz | 1.4 / 1.4 GHz | 同上 `:35-36` |
| HHA | 2.2 GHz | 1.8 GHz | 同上 `:37` |
| L2B | 2.2 GHz | 1.8 GHz | 同上 `:40` |
| SLLC | — | 1.8 GHz | bottom `:50` |
| COC | 2.5 GHz | — | `coalesce_buffer.cfg:1` |
| 3DIO | 2.5 GHz | 2.5 GHz | `3Dio.cfg:2` |
| HBM DMC | 1.6 GHz | 1.6 GHz | `TopologyAndIDMap.cfg:43` |
| L3T / L3D / CPU | 2.0 GHz | 2.0 GHz | 同上 `:41-42,49` |

频比：top `aic_to_ring_frequency_ratio 1`；bottom `aic_to_ring_frequency_ratio 1.0909`（配置原值，与 1.8/1.4 频率表不一致，按配置读取）、`sllc_to_ring_frequency_ratio 1.0`。实现按配置文件读取，不硬编码。

## 5. 容量与带宽

### 5.1 L2

| 项 | 值 | 依据 |
| --- | --- | --- |
| 每 HHA L2 片数 | 3 | `hha.conf:279` |
| 每 L2 set/way/line | 512 / 10 / 256 B | `hha.conf:367-369`；`p_sectorNumPerCacheLine=4` |
| 每 HHA 容量 | 3 × 512 × 10 × 256 B = 3,932,160 B（3.75 MiB / 3.93 MB） | 推导 |
| 全芯片 | 3,932,160 B × 188 = 739,246,080 B（705 MiB / 739 MB） | 推导；`l2_size=720 MiB` 不是 HHA 参数（A11） |

### 5.2 HBM

| 项 | 值 | 依据 |
| --- | --- | --- |
| 每 HHA DMC 数 | 2 | `TopologyAndIDMap.cfg:20` `mbridge_channels 2`；`hha.conf:467` `p_dmc_cnt_per_pipe=1.0` × 2 pipe |
| DMC 总数 | 376 | 实测 `HBMCLog`；`msd_interleave_way_cnt=376` |
| JEDEC 位宽 / BL | 32 bit / BL8 | `48BA_zhuque_hbm3_9600M.ini:1,8` |
| tDFI | 0.834 ns | 同上 `:7` |
| DRAM 有效带宽/通道 | 32 B / 0.834 ns = **38.4 GB/s** | 推导 |
| 全芯片 DRAM 峰值 | 38.4 × 376 = **14.44 TB/s** | 推导 |
| DMC 接口 | 256 bit × 1.6 GHz / 8 = 51.2 GB/s | `DMC_DATA_BUS_BITS=256`；DMC clk 1.6 GHz |

> **异常 A2**：HBM 配置文件 `hbmsystem.ini:5` 写 `DMC_RATE=9600`，而 `TopologyAndIDMap.cfg:43` 的 `hbm_dmc_clk_frequency=1.6` 是 DMC 控制器时钟。两者不是同一口径：38.4 GB/s 由 JEDEC 32 bit/BL8/tDFI 决定，与 `DMC_RATE` 数值无关；文档与实现统一采用 38.4 GB/s，不采用旧文档的 307.2 GB/s（那是把 256 bit × 9600 Mbps 误当 DRAM 通道带宽）。

### 5.3 其它

- COC 内部 DAT：`512 bit × 2 flit/cycle / 8 = 128 B/cycle` @2.5 GHz = 320 GB/s/COC/方向（`coalesce_buffer.cfg:42-43`）。
- 3DIO：128 B/flit（RSP/DAT 2 子通道 × 64 B）@2.5 GHz（`3Dio.cfg:44`，`3Dio.cpp:230-245`）。
- L2Buf：512 bit 内部总线；RSP/DAT 各 2 子通道，DAT 128 B/cycle（`L2Buf.csv:12-14`）。
- `1981_model.toml` 的 `ddr_size=1 GB` 是 STARS 模型参数，不是 HBM 物理容量；12top 可寻址窗口见 §6。

## 6. 地址窗口

### 6.1 MSD（`parameter_base/msd.cfg`）

```
msd_window_cnt         = 3
msd_window_enable      = 0x3fff
msd_interleave_way_cnt = 376
base = (0x8000000000, 0xC000000000, 0x0)
size = (0x2F00000000, 0xBC0000000, 0xBC0000000)
```

| 窗口 | Base | Size | 容量 | `sizeMsb`（size-1 的最高位） |
| --- | --- | --- | --- | --- |
| 0 | `0x8000000000` | `0x2F00000000` | 188 GiB | **37** |
| 1 | `0xC000000000` | `0xBC0000000` | 47 GiB | **35** |
| 2 | `0x0` | `0xBC0000000` | 47 GiB | **35** |

`TMsd.cpp:130-144` 为**每个窗口单独**计算 `m_sizeMsb`；`TDaw.cpp:804-810` 使用命中窗口的 `sizeMsb`。因此不存在“所有窗口统一取 34”的行为；旧文档的 34/截断结论只适用于 6top 的窗口尺寸。12top af01 地址全部落在窗口 0（`sizeMsb=37`）。

`chip_addr_offset = 0x10000000000`（1 TB），`addr = pa & (chip_addr_offset-1)` 后再匹配窗口（`daw.cfg:63`；`TMsd.cpp:209-224`）。

### 6.2 关键区域

| 区域 | 地址 | 依据 |
| --- | --- | --- |
| AIC 指令空间 `InstSpace` | `0x600000000 - 0x61fffffff`（512 MB） | `daw.cfg:5` |
| HHA 通用窗口 | `0x0-0x1affffffff`、`0x800000000-0xaeffffffff`、`0xc00000000-0xcbbfffffff` 等 | bottom `daw.cfg` HHA 条目 |
| af01 输入 | 首条 `0x90c0000000`；18 个条目均写 size `0xceb8000`（216.7 MB），其余为偏移 | `case/mbtest_af01_*/mb_test_self_task.toml:13-137` |
| af01 输出 | `0x90d9d70000`，size `0xceb8000` | 同上 `:139-144` |
| af01 参数 | `0x9080000000` | 同上 `:4-5` |
| af01 BIN | `0x9040000000` | 同上 `:146-148` |

> **待确认 O1**：18 个 `input_para_array` 条目都写 `size=0xceb8000`，且 `addr` 是 `0x0/0x1/0x100/...` 之类的段内偏移；结合 `hbm_para_offset_en=1` 与 `para_offset`，实际访存基址/步进需按 kernel/task 下发逻辑核对，见 `07` §3.3 与 `11` O1。

## 7. 生效配置文件（实现必须读这些）

| 配置 | 被谁读取 | 关键内容 |
| --- | --- | --- |
| `soc_md.cfg` | `SoC_MD::read_configure_file` | die 数/类型、main clk 2.8 |
| `parameter_AI_top/TopologyAndIDMap.cfg` | `TSocCfg::initial`（top die） | 时钟、20 CA port、`port_cnt_per_aic=2`、`direct_link_l2_cnt=1` |
| `parameter_AI_bottom/TopologyAndIDMap.cfg` | 同上（bottom die） | 时钟、`l2buf_per_port=0`、`hhaChiPortNum=0`、`direct_link_l2_cnt=1` |
| `parameter_AI_top/coalesce_buffer.cfg` | `TCoalesceBuf` | 2.5 GHz、每实例 2 ring port + 1 IO port、聚合参数 |
| `parameter_base/3Dio.cfg` | `T3Dio` | 2.5 GHz、buffer/credit/latency |
| `parameter_AI_bottom/hha.conf` | `hha_top` | L2、队列、延迟、DMC |
| `parameter_AI_bottom/L2Buf.csv` | `SoC.cpp:595` `cfgPath + "L2Buf.csv"` | **生效副本**：512 bit、8 bank/2 group、ratio 3 |
| `parameter_base/L2Buf.csv` | 本路径不读 | 另一份 1024 bit/4 group 的副本，**不要用于 12top bottom die**（异常 A3） |
| `parameter_AI_bottom/daw.cfg` | `TDaw` | mode 4、188 HA、IPoly 8 行、port 表、3DIO/SLLC 映射 |
| `parameter_AI_top/daw.cfg` | `TDaw`（top） | COC/3DIO 端口、本地 3DIO 表（0..7）、地址窗口 |
| `parameter_base/msd.cfg` | `TMsdCtrlMgr` | 3 窗口、376 way |
| `parameter_base/sllc_d2d_common.toml` | `T3_SLLC_TOP` | PHY 1.8 GHz、`[latency]` 12top 生效值 |
| `parameter_base/public.ini` | DRAMSim | `SYSTEM_CONFIG="hbmsystem"`、`ZHUQUE_ENABLE=true`、`ZHUQUE_BA_MODE=48` |
| `parameter_base/HBM/hbmsystem.ini` | DRAMSim | `DDR_TYPE=hbm3`、`DMC_RATE=9600`、`NUM_CHANS=1` |
| `parameter_base/HBM/48BA_zhuque_hbm3_9600M.ini` | DRAMSim（`esl/MODEL/HBM_121/DDR_MST/MemorySystemTop.cpp:835-840`） | 实际 DRAM 时序 |
| `parameter_base/pi_tdm.ini` | `LPSystemTop` | TDM 阈值 |

## 8. 已知配置异常（记录，不修改）

| ID | 现象 | 影响 | 处理 |
| --- | --- | --- | --- |
| A1 | bottom ring 有 96 HA port/die，实际 HHA/L2Buf 94/die（188 总数） | 路由可能命中未实例化端口 | 以 188 为设备数；验收检查 port 覆盖 |
| A2 | HBM `DMC_RATE=9600` vs DMC clk 1.6 GHz | 带宽口径易错 | 统一 38.4 GB/s/通道 |
| A3 | `parameter_base/L2Buf.csv` 与 `parameter_AI_bottom/L2Buf.csv` 不同 | bank 数/位宽会差 2× | 12top bottom 用后者 |
| A4 | `soc_md.cfg` 的 `die_type` 行尾注释方向错误 | 可能把 12 top/2 bottom 读反 | 以枚举为准 |
| A5 | DAW `devCnt=188`、HHA port 表 94 个 `0x2xx` + 94 个 `0x702xx`（本地 ring port 段 96，跳过 `0x254/0x255`）、G_L2 94+94、`nWays=47` | 交织/端口表混搭 | 按 `09` 的“配置复现口径”实现；O2 |
| A6 | `parameter_base/msd.cfg` 被旧文档称为“本地改动” | 来源可信度 | 待确认 O3；先按文件值实现 |
| A7 | af01 正常跑 43120 cycles，trace 跑 40880 cycles | 基线不唯一 | 以 43120 为主；O4 |
| A8 | top `daw.cfg` 的 AIC 地址窗口只有 14 个（port 0x1-0xe），`manyring.csv` 有 20 个 CA port | 地址→core 映射细节 | 待确认 O5 |
| A9 | D2U 配置了 16 port/bottom、10 条连线/bottom（共 20 条）指向 die14/15，但 IO die 未实例化 | 0 条有效链路 | 第一版不实现 D2U 数据面 |
| A10 | `L3TAG/L4DAT` 默认不例化（`l3_cache_ca_en=false`） | 不属于主路径 | 不纳入默认模型 |
| A11 | `1981_model.toml` `l2_size=720 MiB`（754,974,720 B）与 HHA tag 容量 705 MiB（3.75 MiB ×188）不一致 | 容量口径易混 | HHA 用 3.75 MiB/HA；`l2_size` 是 AIC/Davinci 模型参数，不用于 HHA |

## 9. 源码/配置索引

- `esl/MODEL/chi_interface/include/chi_common.h:67-73`（DIE_TYPE）
- `esl/TOP/top_Davinci/export_dv200_12top_2bot/soc_md.cfg:11-20`
- `parameter_AI_top/TopologyAndIDMap.cfg:34-43,69,77-89,107-108`
- `parameter_AI_bottom/TopologyAndIDMap.cfg:19-20,34-50,69,77-82,107-108`
- `parameter_AI_top/ring_cfg/manyring.csv:1-54`
- `parameter_AI_bottom/ring_cfg/manyring.csv:1-241`
- `parameter_AI_bottom/daw.cfg:5,10-63,243-332`
- `parameter_base/msd.cfg:4-18`
- `parameter_base/public.ini:1,42`；`parameter_base/HBM/hbmsystem.ini:1-5`；`HBM/48BA_zhuque_hbm3_9600M.ini:1-48`
- `parameter_AI_bottom/hha.conf:253-266,279,342-343,367-369,416,467,611,674,761-763`
- `parameter_AI_bottom/L2Buf.csv:12-14,21-28,38-55,61`
- `parameter_AI_top/coalesce_buffer.cfg:1-13,42-43,83-87,100-106,115,138`
- `parameter_base/3Dio.cfg:1-61`
- `esl/MODEL/SoC_MP_1982/src/SoC.cpp:95-176,526-596,1066-1146`
- `esl/MODEL/Utility/TDaw.cpp:1763-1776,780-852`；`TMsd.cpp:130-224`
- `AF01_L2_REPORT.md`；`log/{HALog,L2Log,HBMCLog,CoalesceLog,3DioLog}`
