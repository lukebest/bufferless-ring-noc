# 01 各层级 Buffer 节点：外部实现方案

> English version: `en/01_buffer_hierarchy.en.md`

## 1. 文档定位与证据分级

本文覆盖 DV200 中显式实现的缓存/缓冲层级节点（L1.5 COC 见 03，HHA 见 02）：

- **L2Buffer**（`L2_Buf::TL2BufTop` / `TL2Bufless`）——AI_BOTTOM_DIE 上经 direct-link 对接 HHA 的 L2 缓冲。
- **L3TAG**（`L3TAG::LLC_top` / `LLC_core`）——CPU 侧 LLC 的 tag/directory 模型。
- **L4DAT**（`L4_Data::L4DatTop` / `L4Dat`）——与 L3TAG 配套的 L3 数据阵列模型。
- **SLLC**——跨 die 的 CHI 链路控制器（已有独立建模方案文档）。

COC（L1.5 聚合 buffer）单列于 `03_coc_coalesce_buffer.md`；HHA（L2 tag/dir 主机侧）单列于 `02_ha_node.md`。
**L2Buffer 已独立成篇**：`07_l2buffer.md`（英文版 `07_l2buffer_en.md`）。端口绑定、bank 调度、credit 与读延迟链路以该文为准；
本文只保留跨节点概览，两者冲突时以 07 为准（差异清单见 `07_l2buffer.md` §7 下的小节）。

范围说明（仓库事实）：

- **L1（L1I/L1D）不在本文范围**：DV200 的 CPU/AI 核 L1 属于核心功能模型内部
  （`esl/MODEL/CORE/` 与 `esl/MODEL/Davinci/davinci_model_v350_supercube/`），并非独立 IP 节点，
  也不通过 CHI 端口对外；若需要单独外部实现 L1，需先在核模型侧定义边界（**待确认**）。
- 本文“各层级 buffer 节点”指 **L1.5（COC，见 03）→ L2Buffer → L3TAG/L4DAT（L3）** 这条显式节点链，外加跨 die 的 SLLC。

证据分级：

- **仓库事实**：代码、配置、日志中可直接核对的内容。
- **外部实现建议**：为替换实现给出的工程建议。
- **待确认**：现有代码/配置不足以确定的项。

## 2. 模块职责、实现边界与集成依赖

### 2.1 层级关系（仓库事实）

```
CPU/AIC 侧:   L3TAG (tag/dir) + L4DAT (data)   —— CoreL3Wrapper 组合
                     │
                     ▼
AI_BOTTOM_DIE:  HHA (hha_core)  ──direct-link──  L2Buffer (TL2Bufless × N)
                     │
                     ▼
                 DMC / HBM_121
跨 die:        SLLC（CHI 链路控制器）
AI_TOP_DIE:    COC（L1.5，见 03）
```

- `L2Buffer` 与 HHA 的连接：`SoC.cpp` 中每个 HHA 的 `chiPortCntPerHha + 4*l2id + ...` 端口与 L2Buf 的 `m_l2BufNumPerPort + 0..3` 对接（`esl/MODEL/SoC_MP_1982/src/SoC.cpp:1118-1146`）。即每 HHA 对应 `m_directLinkL2Cnt` 个 L2Buf 实例，采用 direct-link 端口。参考工程 `TopologyAndIDMap.cfg` 中 `direct_link_l2_cnt 1`、`daw.cfg` 中 `G_L2` 条目 `devCnt=188`（188 个 L2Buf 端口，主端口段 `0x300..0x35f`，其余为 `0x703xx` 扩展段），故每 HHA 直连 1 个 L2Buf、共 188 个实例。
- `L3TAG` + `L4DAT` 由 `CoreL3Wrapper::CreateL3()` 组合：为每个 L3T 创建 `L3TAG::LLC_top`，再创建 `L4_Data::L4DatTop(..., nL3TNum*2, "L3D")`（`esl/MODEL/CoreL3Wrapper/src/CoreL3Wrapper.cpp:330-352`）。
- `L2Buffer_3DSRAM` 是 `L2Buffer` 的可选变体（受 `L2_BUFFER_3DSRAM` 宏控制），当前参考工程未启用；`L3_DAT`、`Davinci_L2Buf` 不在当前 DV200 主例化路径中（**待确认**其保留用途）。

### 2.2 各节点职责

| 节点 | 职责 | 边界 |
| --- | --- | --- |
| L2Buffer | 承接 HHA 与 NOC 之间的 L2 数据缓冲；写合并、读缓冲、bank 调度、SRAM 访问调度（实现细节见 07） | 不含 LLC tag/dir 语义（tag 在 HHA 侧）；本身不是 ring 节点，只经 direct-link 连 HHA |
| L3TAG | LLC tag 查找、directory 维护、snoop 决策、grant/comp 响应 | 不存数据，数据由 L4DAT 承担 |
| L4DAT | L3 数据阵列读写、数据转发、pending forwarding | 不含 tag 语义 |
| SLLC | 跨 die CHI 链路：异步 FIFO、credit、低功耗、PMU | 不做缓存语义，仅链路控制 |

### 2.3 外部实现方式与集成依赖

**外部实现建议**：

- L2Buffer 可用“SRAM + 调度器”的 RTL 实现：bank 阵列（8 bank / 2 bank group）、读写 FIFO、写合并逻辑、pipe FIFO；接口保持 CHI 四通道 + credit。
- L3TAG 可用“tag SRAM + dir SRAM + 状态机”实现，接口为 CHI REQ/RSP/SNP/DAT 与 RAM/DDR 读写请求。
- L4DAT 可用“数据 SRAM + 数据 ID 管理 + 转发通路”实现。
- SLLC 可用标准 CHI 异步桥实现。

**集成依赖**：

- 时钟域：`TopologyAndIDMap.cfg` 中 `noc 1.8GHz`、`hha 1.8GHz`、`l2b 1.8GHz`、`l3t/l3d/l3 2.0GHz`、`sllc 1.8GHz`（`parameter_AI_bottom/TopologyAndIDMap.cfg`）。L2Buffer 的 bank 频率相对核心有 `bank_frequency_ratio=3`（`L2Buf.csv`）。
- 配置来源：`L2Buf.csv`、`l3tag_common.csv`、`L3_DAT.csv`。
- 复位/初始化：各模块 `reset()` / `initial()`；L2Buf 由 `TL2BufTop::work_phase` 推进顶层时钟/日志，每个 `TL2Bufless` 在自身 `work_phase` 内按 `m_l2bufPeriod` 追赶 socTime。

## 3. 对外接口

### 3.1 L2Buffer

**输入/输出**（`esl/MODEL/L2Buffer/include/TL2Buf.h`）：

- CHI 侧：`recvChiFlit()` / `sendChiFlit()`，四通道 REQ/RSP/SNP/DAT。
- 端口分组：rx/tx HA buffer 与 rx/tx NOC buffer（HA 侧与 NOC 侧各一组）。
- credit：`sendCredit()`。

**参数**（`parameter_AI_bottom/L2Buf.csv`）：

| 参数 | 值 | 含义 |
| --- | --- | --- |
| `bus_width` | 512 | 内部数据总线位宽（bit） |
| `max_req_size` | 256 | 单请求最大字节数 |
| `sub_port_cnt_list` | `1 2 1 2` | REQ/RSP/SNP/DAT 子端口数 |
| `bank_frequency_ratio` | 3 | bank 相对核心频率倍率 |
| `bank_log_size` | 6 | bank 内地址位宽（64B） |
| `bank_cnt` | 8 | bank 数 |
| `bank_group_cnt` | 2 | bank group 数 |
| `req_fifo_capacity` | 64 | REQ FIFO 深度 |
| `snp_fifo_capacity` | 64 | SNP FIFO 深度 |
| `mix_queue_capacity` | 64 | 混合队列深度 |
| `rx_dat_buf_capacity` | 512 | 接收数据缓冲深度 |
| `tx_dat_buf_capacity` | 13 | 发送数据缓冲深度 |
| `l2_pipe_depth` | 12 | 流水深度 |
| `rd_buf_depth` | 4 | 读缓冲深度 |
| `correlation_buffer_capacity` | 10 | 关联缓冲容量 |
| `l2_compression_enable` | false | 压缩开关（与 `hha.conf` 同步修改） |
| `l2_compression_latency` / `l2_decompression_latency` | 10 / 10 | 压缩/解压延迟（周期） |
| `merge_buffer_capacity` | 32 | 合并缓冲容量 |
| `merge_buffer_cache_enable` / `merge_buffer_cache_capacity` | false / 16 | 合并缓存开关/容量 |
| `tx_rsp_buf_capacity` | 2 | bufferless 反压 RSP 缓冲 |
| `bank_schd_strategy` | 0 | 0: RR；1: SP WR |
| `bank_group_schd_en` / `bank_conflict_en` | false / true | group 调度/冲突检测开关 |
| `schd_rd_separate_en` / `schd_rd_bank_en` | true / true | 读写分离调度/按 bank 调度 |
| `l2_master_qos_level_num` / `l2_mata_qos_level_num` | 16 / 8 | 主设备/HA 侧 QoS 级别数 |
| `l2_pgrant_qos_wrr_ratio` | `1:1` | pgrant 高低 QoS 比例 |
| `rx_async_latency` / `l2_wr_buf_latency` | 0 / 5 | 接收异步/写缓冲延迟 |
| `level1_bank_log_size` / `level1_bank_cnt` | 9 / 2 | 3DSRAM 变体的一级 bank 参数 |

**时序/握手**：CHI flit 级握手 + credit 流控；内部 bank 调度与 SRAM 访问按 `bank_frequency_ratio` 分频推进。
每实例端口数由 `l2buf_per_port + 4` 决定（参考工程 `l2buf_per_port 0` → 4 个 direct-link 口），
txn 容量 `mix_queue_capacity=64`、`l2_fifolist_en=true` 时另有 128 个 fifolist 专用 entry（见 `07_l2buffer.md` §3.3、§4.6）。

**上下游**：

- 上游：HHA（direct-link，HA 侧端口）。
- 下游：NOC（Ring/CrossStation）。
- 数据面：写请求合并后下发 SRAM/bank；读请求经 rdBuf 与 pipe FIFO 返回。

### 3.2 L3TAG

**输入/输出**（`esl/MODEL/L3TAG/include/LLC_top.h`、`LLC_core.h`）：

- CHI：`RcvReq`、`SendReq/Rsp/Snp/Dat`、`SendGrant`、`SendCompRsp`、`SendSnoopReq`。
- 存储侧：`ReadFromRAM/DDR`、`WriteToRAM/DDR`。
- 维护：`TagLookup`、`LookupDir`、`CheckSnpResponse`。

**参数**（`parameter_AI_bottom/l3tag_common.csv`）：

| 参数 | 值 |
| --- | --- |
| `dir_way_num` | 34 |
| `dir_set_num` | 2048 |
| `tag_way_num` | 24 |
| `tag_set_num` | 2048 |
| `cacheline_bytes` | 128 |
| `data_bus_width` | 256 |
| `soc_data_bus_width` | 1024 |
| `Pipeline Latency` | 6 |
| `Ingress Queue Depth` | 32 |
| `Pipeline Depth` | 6 |
| `Snoop Queue Depth` | 64 |
| `Get DataRam Latency` | 6 |
| `Set DataRam Latency` | 4 |

**上下游**：上游为 CPU cluster / CHI 端口；下游为 L4DAT 与 DDR/RAM。

### 3.3 L4DAT

**输入/输出**（`esl/MODEL/L4DAT/include/L4Dat.h`）：

- `rxChiReqSnp`、`rxChiRsp`、`rxChiDat`、`txChiRsp`、`txChiDat`、`moveFifoToQueue`。

**参数**（`parameter_AI_bottom/L3_DAT.csv`）：

| 参数 | 值 |
| --- | --- |
| `txdat_latency` | 0x3 |
| `txrsp_latency` | 0x2 |
| `pend_forwarding_cycle` | 0x3 |
| `data_bus_width` | 1024 |
| `data_id_max` | 8 |

**上下游**：上游 L3TAG/CHI；下游 L3TAG 与内存。

### 3.4 SLLC

- 接口：跨 die CHI 链路，含异步 FIFO、credit、低功耗握手、PMU。
- 详见仓库既有文档 `esl/MODEL/SLLC/doc/sllc_model_spec.md`。

## 4. 内部结构与关键处理流程

### 4.1 L2Buffer

`TL2BufTop` 持有 `m_l2BufVec`（`TL2Bufless*`），`work_phase` 仅做时钟推进与 `logInterval`（`TL2BufTop.cpp:55-68`）；`m_l2BufVec` 的创建/多 die 切分在构造中（`TL2BufTop.cpp:26-52`）。

`TL2Bufless` 成员：rx/tx HA/NOC buffer、`TL2XbarBuf`、`TL2RdBuf`、rd pipe fifo、pipe monitor、correlation buffer、bank 调度状态。

`work_phase()`（`TL2Buf.cpp:1461-1496`）顺序（仓库事实）：

```
recvChiFlit()                                   # 先收
while (socTime > m_nocIntfFlitTime):
    m_nocIntfFlitTime += m_l2bufPeriod
    sendChiFlit()                               # 发送 flit，按 l2buf 周期追赶
while (socTime > m_nocIntfCreditTime):
    m_nocIntfCreditTime += m_l2bufPeriod
    sendCredit()                                # 返还 credit
while (socTime > m_l2BufTime):
    tick()                                      # 各 buffer tick + bankStatesUpdate
    mergeWrTask() → rdBufPush() → dispatchTaskBank()
    → schdSram() → schdPipeTxHaDat() → logInterval()
```

注意：`sendChiFlit`/`sendCredit` 位于 `tick` 之前、且各自有独立的时间追赶变量，外部实现的周期行为需按此顺序对齐。

关键子流程：

- `rdDispatch()`（`TL2Buf.cpp:1807-1865`）：读请求分发。
- `TL2XbarBuf::wrDispatch()`（`1867-1914`）：写请求跨 bank 分发。
- `dispatchTaskBank()`（`1916-1932`）：任务到 bank 的调度。
- `schdSram()`（`1934+`）：SRAM 访问调度。
- 写合并：`mergeWrTask()`；读缓冲：`rdBufPush()`。

### 4.2 L3TAG

`LLC_core` 状态机覆盖：请求接收 → tag lookup → dir lookup → snoop 决策 → grant/comp 响应 → 数据读写。snoop 响应经 `CheckSnpResponse` 汇总。

### 4.3 L4DAT

请求/响应/数据分别入 FIFO，`moveFifoToQueue` 将 FIFO 内容移入处理队列；数据转发受 `pend_forwarding_cycle` 控制。

### 4.4 异常与边界处理

- FIFO/队列满：L2Buffer 通过 credit 反压；日志中可见 `nocredit`、`buf full` 计数（`log/L2Log/*_state.txt`）。
- 请求越界/超长：`max_req_size=256` 限制；超长请求需拆分（拆分逻辑在上游或 CHI 层，**待确认**具体归属）。
- bank 冲突：由 bank group 与调度器缓解；`bank rd/wr dispatch fail/succ` 计数可观测。
- 压缩：`l2_compression_enable=false` 时压缩通路旁路；开启后按 `l2_compression_latency` / `l2_decompression_latency`（各 10 周期）计延迟，且需与 HHA 压缩元数据（`TMetaMem`）一致。

### 4.5 配置与扩展性

- L2Buffer 的 bank 数、group 数、FIFO 深度均为 CSV 参数，可扩展。
- L3TAG 的 way/set 数可配置；扩大容量需同步调整 tag/dir SRAM 与地址映射。
- L4DAT 的 `data_id_max` 限制并发数据事务数。
- 扩展时需保持 CHI 端口数与 credit 配置一致。

## 5. 性能对齐方案

### 5.1 性能目标与关键指标

| 指标 | 定义 | 来源/公式 |
| --- | --- | --- |
| 带宽 | 总线位宽 × 频率 × 每周期 flit 数 | `bus_width=512bit`、`l2b=1.8GHz`、`data_bus_width=1024bit`（L4DAT） |
| 延迟 | 配置 latency + 流水级数 | `Pipeline Latency=6`、`txdat_latency=3`、`txrsp_latency=2` |
| 吞吐 | 每周期完成的请求/数据数 | 受 FIFO 深度与 bank 调度限制 |
| 并发 | 在途事务数 | `correlation_buffer_capacity=10`、`data_id_max=8`、FIFO 深度 |
| 资源占用 | bank/way/set/pipe 数量 | `bank_cnt=8`、`bank_group_cnt=2`、`tag_way_num=24`、`dir_way_num=34` |

### 5.2 对齐依据与对比对象

- **对齐依据**：以 ESL 模型的配置参数与可观测计数器为基线；不臆造实测数字。
- **对比对象**：
  - L2Buffer：外部 RTL 的 bank 带宽/延迟 vs ESL `TL2Bufless` 的 `bank_frequency_ratio`、`l2_pipe_depth`。
  - L3TAG：外部 tag/dir 查找延迟 vs `Pipeline Latency=6`、`Get/Set DataRam Latency`。
  - L4DAT：外部数据通路延迟 vs `txdat_latency`、`pend_forwarding_cycle`。
  - SLLC：外部链路延迟/带宽 vs 既有 SLLC 模型参数。

### 5.3 验证方法

1. **单元级**：使用模块 `test.h` 或 `SLLC/SLLC_UT` 类 harness（AGENTS.md 建议）。
2. **短仿真**：`csh run.csh 0 run [threads] [cycles]`，确认干净退出与 `whole system exit at cycles` 日志。
3. **计数器比对**：
   - `log/L2Log/L2Buf_*_state.txt`：Rx/Tx HA/NOC DAT/SNP/RSP 计数、bank dispatch fail/succ。
   - `log/HALog/HA_*_state.txt`：DDR 带宽、ChiPort tx/rx 统计。
4. **回归**：`esl/TOP/top_Davinci/basic_regression_test.sh`。
5. **性能采样**：空 workload 日志多为 0，需注入实际负载后采样（**待确认**基线 workload）。

## 6. 实现风险、待确认问题与假设

### 风险

- **端口/credit 不匹配**：L2Buffer 与 HHA direct-link 的端口数、子端口数（`sub_port_cnt_list=1 2 1 2`）必须一致，否则握手失败。
- **时钟域**：bank 频率为核心 3 倍，跨域 FIFO 深度不足会导致吞吐下降。
- **容量扩展**：L3TAG 的 way/set 扩展会改变地址映射，需同步 L4DAT 与 HHA 侧 tag 语义。
- **未启用模块**：`L2Buffer_3DSRAM`、`L3_DAT`、`Davinci_L2Buf` 不在主路径，若复用需先确认其接口。

### 待确认

- （已确认）每 HHA 的 L2Buf 数量 = `direct_link_l2_cnt`（参考工程为 1）；`m_l2BufNumPerPort` 默认 `1`（`chi_common.cpp:341`），但参考工程 `TopologyAndIDMap.cfg:107` 的 `l2buf_per_port 0` 会覆盖为 0（`chi_common.cpp:1127-1131`），即 HA 侧端口从 L2Buf 的端口 0 开始编号；更换拓扑时需确认该项。
- `L2Buffer_3DSRAM` 的启用条件与实际差异。
- `L3_DAT`、`Davinci_L2Buf` 的保留用途。
- L2Buffer 与 HHA 之间 direct-link 的 credit 初值（flit 格式沿用 CHI flit 结构，见 `chi_interface` 的 `CHIReqInfo`/`CHIDatInfo` 等）。
- 性能基线 workload 与目标数值。

### 假设

- 外部实现保持 CHI 四通道语义与 credit 流控。
- 配置参数沿用参考工程 `export_dv200_12top_2bot`。
- 跨 die 链路复用 SLLC 既有方案。

## 7. 源码/配置索引

- `esl/MODEL/L2Buffer/include/TL2BufTop.h`、`TL2Buf.h`
- `esl/MODEL/L2Buffer/src/TL2Buf.cpp`（构造 1329-1403、`work_phase` 1461-1495、调度 1807+）
- `esl/MODEL/L3TAG/include/LLC_top.h`、`LLC_core.h`
- `esl/MODEL/L4DAT/include/L4DatTop.h`、`L4Dat.h`
- `esl/MODEL/CoreL3Wrapper/src/CoreL3Wrapper.cpp:330-352`
- `esl/MODEL/SLLC/doc/sllc_model_spec.md`
- `esl/MODEL/SoC_MP_1982/src/SoC.cpp:1118-1146`
- `esl/TOP/top_Davinci/export_dv200_12top_2bot/parameter_AI_bottom/L2Buf.csv`
- `esl/TOP/top_Davinci/export_dv200_12top_2bot/parameter_AI_bottom/l3tag_common.csv`
- `esl/TOP/top_Davinci/export_dv200_12top_2bot/parameter_AI_bottom/L3_DAT.csv`
- `esl/TOP/top_Davinci/export_dv200_12top_2bot/parameter_AI_bottom/TopologyAndIDMap.cfg`
