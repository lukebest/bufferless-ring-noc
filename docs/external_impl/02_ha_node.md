# 02 HA 节点（HHA）：外部实现方案

> English version: `en/02_ha_node.en.md`

## 1. 文档定位与证据分级

本文覆盖 DV200 的 Home Agent 节点：顶层 `hha_top` 与核心 `hha_core`（`esl/MODEL/MATA`）。

- **仓库事实**：`hha_top.h/.cpp`、`hha_core.h/.cpp`、`parameter_AI_bottom/hha.conf`、`TopologyAndIDMap.cfg`、日志 `log/HALog/HA_*_state.txt`。
- **外部实现建议**：为 RTL/第三方 HA 替换给出的工程建议。
- **待确认**：代码/配置不足以确定的项。

## 2. 模块职责、实现边界与集成依赖

### 2.1 职责

HHA 是内存侧 Home Agent，承担：

- CHI 请求接入与协议处理（REQ/RSP/SNP/DAT）。
- L2 tag/directory 维护（每 HHA 多个 L2）。
- 一致性 snoop 决策与响应。
- 锁表（lock table）、合并缓冲（merge buffer）、协议队列（protocol queue）。
- 内存命令/数据管理（mem cmd/dat mgr）与 DMC 接口。
- 数据/元数据存储（`memory` + `TMetaMem`）。
- PV/TLM 功能访问接口、日志/PMU/功耗事件。

### 2.2 实现边界

- HHA 不实现 DDR 时序；DDR 时序由 `HBM_121`（`LPSystemTop` + DRAMSim）承担。
- HHA 的 L2 是 tag/dir + 数据缓冲语义，物理数据缓冲由 `L2Buffer` 承担（direct-link）。
- 跨 die 一致性由 SLLC/CHI 链路承载。

### 2.3 外部实现方式与集成依赖

**外部实现建议**：

- 用 CHI Home Node RTL 实现：CHI 端口 + 协议引擎 + tag/dir SRAM + 锁表/合并缓冲 + DMC 命令队列。
- 数据面可复用外部 SRAM 控制器；元数据（压缩）单独 SRAM。
- 保留 PV/TLM 旁路接口用于功能验证。

**集成依赖**：

- 时钟：`hha 1.8GHz`、`noc 1.8GHz`、`l2b 1.8GHz`、`hbm_dmc 1.6GHz`（`TopologyAndIDMap.cfg`）。
- 配置：`hha.conf`。
- 拓扑：`daw.cfg` 中 `HApartitionNum 16`；`mem_type HBM_HHA`；`direct_link_hha_l2 true`。
- 与 L2Buffer 的 direct-link 连接（`SoC.cpp:1118-1146`）。
- 与 HBM_121 的 DMC 接口（`m_pDdrInf`）。

## 3. 对外接口

### 3.1 CHI 接口

- 四通道：REQ/RSP/SNP/DAT。
- `hha_core` 持有 CHI ports、rx/tx buffer、credit。
- `work_phase` 中按 NOC/MATA 较低频推进 TX flit/credit。

### 3.2 PV / TLM 接口（`hha_top`）

- `pv_tgt_ptr`：`simple_target_socket`，注册 `recv_info_from_dev`。
- `interrupt_ptr`：`simple_initiator_socket`，用于 DMA 中断。
- `PvInterface pv`：回调 `pvMemAccess(type, addr, size, data, core_id)`。
- `pvMemAccess` 支持 Fetch/Store 等访问类型。

### 3.3 存储侧接口

- `m_pDataMem`（`memory`）：数据存储。
- `m_pMetaMem`（`TMetaMem`）：压缩元数据。
- `m_pDdrInf`：DMC/DDR 接口（每 pipe 一个 DMC，`p_dmc_cnt_per_pipe=1.0`）。
- `mem cmd/dat mgr`：内存命令与数据管理。

### 3.4 参数（`parameter_AI_bottom/hha.conf`）

| 参数 | 值 | 含义 |
| --- | --- | --- |
| `p_hha_data_delay` | 2 | 数据延迟 |
| `p_sub_port_cnt_list` | `1,2,1,2` | REQ/RSP/SNP/DAT 子端口数 |
| `p_ingress_queue_num` | 1 | 入口队列数 |
| `p_req_mem_size` | 512 | 请求内存大小 |
| `p_rx_req_buffer_depth` | 10 | 接收 REQ 缓冲深度 |
| `p_tx_req_buffer_depth` | 17 | 发送 REQ 缓冲深度 |
| `p_l2_cnt_per_hha` | 3 | 每 HHA 的 L2 数 |
| `p_pipelineCnt` | 2 | 流水线数 |
| `p_hardenCnt` | 1 | harden 数 |
| `p_dmcDatBusWidthInBit` | 256 | DMC 数据总线位宽 |
| `p_dmcBusrtSizeInByte` | 32 | DMC burst 字节数 |
| `p_sectorNumPerCacheLine` | 4 | 每 cacheline sector 数 |
| `p_dirSetCntPerL2` | 512 | 每 L2 的 dir set 数 |
| `p_l2CacheDirWayCnt` | 10 | L2 dir way 数 |
| `p_l2CacheTagWayCnt` | 10 | L2 tag way 数 |
| `p_protocol_que_depth` | 88 | 协议队列深度 |
| `p_lock_table_capacity` | 192 | 锁表容量 |
| `p_merge_buffer_capacity` | 62 | 合并缓冲容量 |
| `p_dmc_cnt_per_pipe` | 1.0 | 每 pipe 的 DMC 数 |
| `p_txdat_limit_en` / `p_txdat_limit_byte_per_cycle` / `p_txdat_limit_threshold` | true / 44 / 1024 | DAT 发送限流 |
| `p_retry_many_cnt_threshold` / `p_retry_many_timeout_cycle_threshold` | 5 / 10000 | 重试次数/超时（周期） |

### 3.5 时序/握手

- CHI flit 级握手 + credit 流控。
- HHA 内部按 `pipelineCnt=2` 条流水推进。
- TX 侧按频率追赶（`work_phase` 中按 NOC/MATA 较低频推进）。

### 3.6 上下游

- 上游：NOC/Ring（CHI 端口）、CPU/AIC（PV/TLM）。
- 下游：L2Buffer（direct-link）、DMC/HBM_121。
- 对端：SLLC/跨 die CHI。

## 4. 内部结构与关键处理流程

### 4.1 `hha_top`

成员（`hha_top.h:53-169`）：

- `m_pHhaCfg`（`THHhaCfg`）、`m_hhaCoreArray`。
- `m_pDataMem`、`m_pMetaMem`。
- `pv_tgt_ptr`、`interrupt_ptr`、`pv`。
- `m_pHhaTopLog`、`m_pHhaL2CacheSumLog`。
- `m_pPowerPmuEventMgr`、`m_pSdmaSpecialEventMgr`（可选）。

构造流程（`hha_top.cpp`）：

1. 读取 `socCfg`，`m_hhaNum`，`initial_ports(0,0)`。
2. 创建 `THhaCfg`，校验 CXL 列表长度。
3. 构建 `m_chiPortCfgArray`。
4. 按 `memDieIndex` 计算 `startHhaId`，创建 `hha_core`。
5. 汇总 `m_caIdSysList`。
6. 校验压缩粒度与 interleave。
7. 创建日志、PV 端口、`PvInterface`、`memory`、`TMetaMem`。
8. 绑定 `getHhaIdFunc` / `getHhaPortFunc` / `getHomeRemotePortIdFunc` 到 DAW。
9. `dirLoadDump()` / `dirPreload()`。
10. 可选功耗 PMU、SDMA 事件、压缩初始化。

### 4.2 `hha_core`

成员（`hha_core.h:92-260`）：

- 资源池、`m_hhaCfg`、rx/tx buffer。
- lock table、merge buffer、protocol queue、pipe IRS buffer。
- dir/tag 数组。
- DMC 接口、mem cmd/dat mgr、preactive mgr。
- DIDT、waterline、SDMA 相关。

构造（`hha_core.cpp:55-234`）：priority=18；创建 req mem、retry、sleep buf、CHI ports、资源池、MPAM/BitMap、lock table、merge buffer、trans mgr、pipe irs buf、dir 数组、protocol queue、DDR 接口、mem cmd/dat mgr、preactive mgr。

### 4.3 `work_phase()`（`hha_core.cpp:952-1114`）

```
recvChiFlit()                                   # 0. RX，全部通道按 RING 频率
#ifdef !ZPT_INTF
  m_pDdrInf->work_phase() / rxMemDat() / rxMemWrsp() / txMemDatReady()
#endif
# 2. TX FLIT（REQ/RSP/SNP 一组、DAT 一组，分别独立追赶）
  flitPeriod/datFlitPeriod/creditPeriod/dataCreditPeriod 初值 = nocClkPeriod
  仅当 nocFrequency >= hhaFrequency 时改用 m_hhaCfg.m_nocIntf*Period
  while (socTime > m_nocIntfFlitTime):    chiTxReq/chiTxRsp/chiTxSnp
  while (socTime > m_nocIntfDatFlitTime): 衰减 txDatAccumCnt → chiTxDat
# 3. TX CREDIT：清零 req/rsp/snp/dat 的 TxCrdtSucc 计数，再按周期发 credit
→ HHA work：direct-link chiTx*、credit、cycleStats、clkTick
             req/rsp/dat/snp process、mem cmd/dat、preactive
→ SDMA
→ TX mem cmd/dat
```

- 外部实现需复刻「NOC 频率 ≥ HHA 频率才用 HHA 侧周期，否则用 NOC 周期」的选频逻辑（`hha_core.cpp:969-980`），否则 TX 追赶速率与模型不符。
- DAT 侧另有字节/周期限流累加器 `m_txDatAccumCnt`（按端口/子通道），发送时累加、每 DAT 周期衰减 `m_txDatLimitBytePerCycle`；参考工程 `p_txdat_limit_en=true`、`p_txdat_limit_byte_per_cycle=44`、`p_txdat_limit_threshold=1024`（`hha.conf:761-763`，注释给出 44×2×1.8G×96≈15T/B/底 die 的核算方式）。
- `ZPT_INTF` 编译宏关闭时（默认），DDR 接口工作与内存数据接收在 RX 之后立即执行。

### 4.4 异常与边界处理

- 锁表满：`p_lock_table_capacity=192`，满时反压/重试。
- 协议队列满：`p_protocol_que_depth=88`。
- 合并缓冲满：`p_merge_buffer_capacity=62`。
- 重试：retry buffer、`checkReqRetryManyState` 类逻辑（COC 侧亦有同名检查）。
- 超时/重试：HHA 侧有 `RetryMany` 超时机制——`isRetryManyReqTimeout()` / `isRetryManyReqTimeoutOtsdReady()`（`hha_core.cpp:17422`、`17433`），当重试次数 ≥ `p_retry_many_cnt_threshold=5` 且等待 ≥ `p_retry_many_timeout_cycle_threshold=10000`（`hha.conf:169-171`）时标记 `flit_isRetryManyTimeout`。锁表超时检查仅在 COC 侧（`CoalesceBufLockTable.cpp`）。
- 压缩：`m_pMetaMem` 元数据；压缩粒度需 ≥ `s_metaDataLogSize`。
- 多 die：`m_domainNum > 1 && m_memDieNum > 1` 时按 die 切分 HHA。

### 4.5 配置与扩展性

- `p_l2_cnt_per_hha`、`p_pipelineCnt`、`p_hardenCnt` 可调。
- `p_dirSetCntPerL2`、`p_l2CacheDirWayCnt`、`p_l2CacheTagWayCnt` 决定容量。
- `p_dmcDatBusWidthInBit`、`p_dmcBusrtSizeInByte` 决定 DMC 带宽。
- 扩展 HHA 数量需同步 `daw.cfg` 的 `HApartitionNum` 与 `TopologyAndIDMap.cfg`。

## 5. 性能对齐方案

### 5.1 性能目标与关键指标

| 指标 | 定义 | 依据 |
| --- | --- | --- |
| 带宽 | DMC 数据位宽 × 频率 | `p_dmcDatBusWidthInBit=256`、`hbm_dmc=1.6GHz` |
| 延迟 | `p_hha_data_delay` + 流水级 + DMC 延迟 | `p_hha_data_delay=2`、`pipelineCnt=2` |
| 吞吐 | 每周期处理的请求/数据数 | protocol queue 深度、merge buffer、lock table |
| 并发 | 在途事务数 | `p_protocol_que_depth=88`、`p_lock_table_capacity=192`、`p_merge_buffer_capacity=62` |
| 资源占用 | L2 数、way/set、DMC 数 | `p_l2_cnt_per_hha=3`、`p_dirSetCntPerL2=512`、`p_dmc_cnt_per_pipe=1.0` |

### 5.2 对齐依据与对比对象

- **对齐依据**：`hha.conf` 参数与 `log/HALog/HA_*_state.txt` 计数器。
- **对比对象**：
  - 外部 HA 的 CHI 处理吞吐 vs ESL `hha_core` 的 protocol queue/lock table 容量。
  - 外部 HA 的 DMC 带宽 vs `256bit × 1.6GHz`。
  - 外部 HA 的 tag/dir 查找延迟 vs `p_l2CacheTagWayCnt`/`p_dirSetCntPerL2` 配置下的模型行为。

### 5.3 验证方法

1. **短仿真**：`csh run.csh 0 run [threads] [cycles]`，检查干净退出。
2. **HA 日志**：`log/HALog/HA_*_state.txt` 中的 Compression、req data byte、DDR bandwidth、ChiPort tx/rx 统计。
3. **L2 日志**：`log/L2Log/L2Buf_*_state.txt` 验证 direct-link 流量。
4. **HBM 日志**：`log/HBMCLog/HBMC_*_state.txt` 验证 DMC 侧带宽/效率。
5. **回归**：`basic_regression_test.sh`。
6. **基线**：空 workload 日志多为 0，需注入实际负载（**待确认**基线 workload）。

## 6. 实现风险、待确认问题与假设

### 风险

- **direct-link 端口映射**：HHA 与 L2Buffer 的端口索引必须严格一致（`chiPortCntPerHha + 4*l2id + ...`）。
- **多 die 切分**：`m_domainNum`/`m_memDieNum` 配置错误会导致 HHA 数量与 ID 映射错误。
- **压缩元数据**：压缩粒度与 `s_metaDataLogSize` 不匹配会断言失败。
- **PV 旁路**：外部实现若去掉 PV 接口，功能验证与 CPU 访问路径会中断。
- **频率追赶**：HHA 与 NOC 频率不同，TX 侧追赶逻辑缺失会导致 flit 堆积。

### 待确认

- 精确 HHA 数量（`daw.cfg` 中 `HApartitionNum 16` 与日志中 HHA ID 的对应关系）。
- （已确认）HHA 重试类超时见上节 `RetryMany` 机制；DMC 命令侧 `isTimeout` 标记参与调度优先（`hha_core.cpp:2071`、`2135`），其置位来源为**待确认**。
- `p_req_mem_size=512` 的单位与用途。
- `m_pMetaMem` 的容量与压缩算法细节。
- 性能基线 workload 与目标数值。

### 假设

- 外部实现保持 CHI 四通道语义与 credit 流控。
- 配置沿用 `parameter_AI_bottom/hha.conf`。
- DMC 接口与 `HBM_121` 的 AXI 风格接口兼容。

## 7. 源码/配置索引

- `esl/MODEL/MATA/hha_top.h`、`hha_top.cpp`
- `esl/MODEL/MATA/hha_core.h`、`hha_core.cpp`（构造 55-234、`work_phase` 952-1114）
- `esl/MODEL/MATA/` 其余子模块（lock table、merge buffer、protocol queue、DIDT 等）
- `esl/TOP/top_Davinci/export_dv200_12top_2bot/parameter_AI_bottom/hha.conf`
- `esl/TOP/top_Davinci/export_dv200_12top_2bot/parameter_AI_bottom/daw.cfg`
- `esl/TOP/top_Davinci/export_dv200_12top_2bot/parameter_AI_bottom/TopologyAndIDMap.cfg`
- `esl/MODEL/SoC_MP_1982/src/SoC.cpp:1118-1146`
- `log/HALog/HA_*_state.txt`
