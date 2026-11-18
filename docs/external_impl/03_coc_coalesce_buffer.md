# 03 COC 模块（Coalesce Buffer / L1.5）：外部实现方案

> English version: `en/03_coc_coalesce_buffer.en.md`

## 1. 文档定位与证据分级

本文覆盖 DV200 的 COC 模块，即 `TOP_DIE/COALESCE_BUFFER` 下的 `TCoalesceBuf`。

- **仓库事实**：`CoalesceBuf.h/.cpp`、各子模块头文件、`parameter_AI_top/coalesce_buffer.cfg`、`Ring/doc/ring_model_spec.md`、日志 `log/CoalesceLog/coalesce_*_perf.txt`。
- **外部实现建议**：为 RTL/第三方实现给出的工程建议。
- **待确认**：代码/配置不足以确定的项。

关键定位（仓库事实）：

- COC 不是 L2，而是 AI_TOP_DIE 的 **L1.5 聚合 buffer**，在 Ring 上以 `COC` deviceType 接入（`esl/MODEL/Ring/doc/ring_model_spec.md:720`）。
- 例化位置：`esl/MODEL/SoC_MP_1982/src/SoC.cpp:1114`。
- Ring 配置中 COC 设备 ID 为 `0x40..0x4f`，每 top die 16 个 COC，每个 2 ring port，使用 `port_coc.toml`（`parameter_AI_top/ring_cfg/manyring.csv`）。

## 2. 模块职责、实现边界与集成依赖

### 2.1 职责

- 汇聚多个 AI core 的请求（coalesce domain）。
- 对可合并请求进行聚合（coalesce），减少下行请求数。
- 作为 L1.5 缓存/缓冲，承接 Ring（NOC）与 3DIO/IO 端口之间的流量。
- 维护 tag（可选）、锁表、合并表、发送请求缓冲、冲突缓冲、旁路 FIFO、退休管理。
- 提供 DIDT 监控与性能计数。

### 2.2 实现边界

- COC 不承担 HHA 的目录/一致性 Home 语义。
- COC 不实现 DDR 时序。
- tag 功能可通过 `p_tag_enable` 关闭（参考工程为 `false`），此时仅做缓冲/聚合。

### 2.3 外部实现方式与集成依赖

**外部实现建议**：

- 以“多端口 CHI 汇聚 + 合并表 + 锁表 + 发送队列”的 RTL 实现。
- 聚合逻辑可用 CAM/哈希表匹配地址（按 cacheline/sector）。
- 缓冲用 SRAM/FIFO；tag 可选。
- 保留 DIDT 监控接口用于功耗/性能观测。

**集成依赖**：

- 时钟：`2.5GHz`（`coalesce_buffer.cfg` 的 `p_frequency=2.5`）。
- Ring 端口：`p_ring_port_cnt=2`；IO 端口：`p_io_port_cnt=1`；cache 端口：`p_cache_port_cnt=4`。
- 与 3DIO：COC 的 IO_PORT 对接 3DIO 的 src 端口（`SoC_MD.cpp:929-1000`）。
- 与 Ring：以 `COC` deviceType 接入（`port_coc.toml`）。
- 配置：`parameter_AI_top/coalesce_buffer.cfg`。

## 3. 对外接口

### 3.1 CHI 接口

- `recvChiFlit()` / `sendChiFlit()`：四通道 REQ/RSP/SNP/DAT。
- `sendCredit()`：credit 返还。
- 端口类型：RING_PORT、IO_PORT、CACHE_PORT（`initial()` 中按 `socCfg.m_coalesceBufPortNum` 与 `m_ioPortCnt` 创建）。

### 3.2 参数（`parameter_AI_top/coalesce_buffer.cfg`）

| 参数 | 值 | 含义 |
| --- | --- | --- |
| `p_frequency` | 2.5 | 频率（GHz） |
| `p_ring_port_cnt` | 2 | Ring 端口数 |
| `p_io_port_cnt` | 1 | IO 端口数 |
| `p_cache_port_cnt` | 4 | Cache 端口数 |
| `p_local_pipeline_cnt` | 4 | 本地流水线数 |
| `p_schedule_buffer_size` | 32 | 调度缓冲深度 |
| `p_lock_table_capacity` | 96 | 锁表容量 |
| `p_tx_req_buf_capacity` | 8 | 发送请求缓冲容量 |
| `p_bypass_fifo_size` | 2 | 旁路 FIFO 深度 |
| `p_dpipe_dat_fifo_size` | 8 | 数据 pipe FIFO 深度 |
| `p_bus_size_in_bit` | 512 | 内部总线位宽 |
| `p_cacheline_size` | 256 | cacheline 字节数 |
| `p_interleave_size` | 512 | interleave 字节数 |
| `p_coalesce_domain_core_cnt` | 20 | 聚合域 core 数 |
| `p_coalesce_buffer_max_coalesce_number` | 10 | 最大聚合数 |
| `p_tag_enable` | false | tag 开关 |
| `p_cache_replacement_policy` | 1 | 替换策略（SRRIP） |
| `p_didt_monitor_enable` | true | DIDT 监控开关 |
| `p_sub_channel_cnt` | `1,2,1,2` | REQ/RSP/SNP/DAT 子通道数 |
| `p_way_cnt` | 8 | cache 路数 |
| `p_local_set_cnt` | 64 | 本地 set 数 |
| `p_sector_cnt` | 4 | 每 cacheline sector 数 |
| `p_super_pipeline_cnt` | 1 | super pipe 数 |
| `p_cache_bank_num_per_pipe` | 2 | 每 pipe cache bank 数 |
| `p_cache_rd_lat` / `p_cache_wr_lat` | 9 / 1 | cache 读/写延迟（周期） |
| `p_rx_*_buffer_size` | 5（REQ/RSP/SNP/DAT） | 接收缓冲深度 |
| `p_tx_req/rsp/snp/dat_buffer_size` | 4/3/4/1 | 发送缓冲深度 |
| `p_rx_/p_tx_buffer_*_lat` | REQ/RSP/SNP=1 或 4，DAT=1 | 缓冲延迟 |
| `p_dat_flit_throughput` | 2 | DAT flit 每周期吞吐 |
| `p_pipe_interleave_mode` / `p_set_interleave_mode` | 0 / 5 | pipe / set 交织模式 |
| `p_channel_interleave_bit` | 10 | REQ/SNP 通道交织位 |
| `p_top_use_snp_channel_for_req` | true | top 侧 REQ 走 SNP 通道 |
| `p_strict_order_en` | true | 严格序（不可缓存读必回 compAck） |
| `p_doze_req_bypass_en` | true | 锁表满时 doze 旁路 |
| `p_doze_cancel_timeout_threshold` / `p_short_doze_cancel_timeout_threshold` | 8 / 1 | doze 取消超时 |
| `p_lock_table_timeout_cycle` | 40000 | 锁表请求超时 |
| `p_schd_buf_timeout_cycle` | 10000 | 调度缓冲超时 |
| `p_schdbuf_full_policy` | 0 | 0: bypass；1: backpress ring |
| `p_coalesce_buffer_rd_txreq_limit_*` | en=1，62 B/cyc，阈值 4096 | 下行 REQ 限流 |
| `p_retry_many_*` | cnt=3，timeout 关闭，5000 周期 | 重试类超时 |
| `p_coalesce_parallel_enable` | false | 并行聚合开关 |

### 3.3 时序/握手

- CHI flit 级握手 + credit。
- 内部流水：`p_local_pipeline_cnt=4`。
- 发送侧经 trans bus 调度（`transBusSchd`）。

### 3.4 上下游

- 上游：AI core / cache 侧（CACHE_PORT）、Ring（RING_PORT）。
- 下游：3DIO（IO_PORT）→ AI_BOTTOM_DIE Ring → HHA/L2。
- 对端：Ring 上的 COC deviceType。

## 4. 内部结构与关键处理流程

### 4.1 顶层结构（`CoalesceBuf.h:67-258`）

成员：

- 端口/流水：`m_totalPortNum`、`m_subChnlCnt`、`m_totalPipeCnt`、`m_portInfoList`。
- 子模块：
  - `m_decoder`（`TCoalesceBufDecoder`）
  - `m_pSchdBufMgr`（调度缓冲）
  - `m_pCpipeMgr`（流水线管理）
  - `m_pTagMgr`（tag，可选）
  - `m_pLockTableMgr`（锁表）
  - `m_pCoalesceTableMgr`（合并表）
  - `m_pTxReqBufMgr`（发送请求缓冲）
  - `m_pTransBusMgr`（传输总线）
  - `m_pCnflBufMgr`（冲突缓冲）
  - `m_pBypassFifoMgr`（旁路 FIFO）
  - `m_pRetiredMgr`（退休管理）
- 资源池、性能管理 `m_perfMgr`、DIDT 监控。

### 4.2 构造与初始化

- 构造（`CoalesceBuf.cpp:46-105`）：2.5GHz 配置、`initial_ports`、创建各子模块。
- `initial()`（`CoalesceBuf.cpp:227-326`）：
  - RING_PORT 数量来自 `socCfg.m_coalesceBufPortNum`。
  - IO_PORT 数量来自 `m_ioPortCnt`。
  - 配置 trans bus 调度信息。

### 4.3 `work_phase()`（`CoalesceBuf.cpp:346-400`）

每周期（`m_period` 追赶 socTime）：

```
衰减每端口/子通道的 tx DAT / REQ / SNP 限流累加器（按 p_*_limit_bytes_per_cycle）
→ decode
→ schdBufMgr.tick / cnflBufMgr.tick / lockTableMgr.tick
→ sendChiFlit            # sendChiCredit 在此处被注释，credit 在收包后统一发送
→ reqProcess / rspProcess / snpProcess / datProcess
→ sendChiCredit
→ transBusSchd
→ DIDT tick → cyclePerf → periodic print
→ m_cycle++ / m_absoluteTime += m_period
```

限流：`m_txDatAccumBytes`、`m_txReqAccumBytes`、`m_txSnpAccumBytes` 每周期减去
`m_limitTxDatBytesPerCycle` / `m_limitTxRdReqBytesPerCycle`，发送时累加；对应配置
`p_coalesce_buffer_rd_txreq_limit_*` / `p_coalesce_buffer_txdat_limit_*` 的字节/周期配额。
外部实现需复刻该「累加器衰减」模型，否则突发流量下的限流曲线会偏离。

### 4.4 请求处理与流水（`CoalesceBufPipeline.cpp`）

流水状态 `EPipeState`：`PIPE_STAGE_1` → `PIPE_STAGE_2` → `PIPE_STAGE_3` → `PIPE_STAGE_4` → `PIPE_DONE`。

- **STAGE_1**：统计 coalesce 成功/失败/非聚合请求（`m_totalCoalesceSuccReqCnt` 等）。
- **STAGE_2**：若允许 tag 访问且命中合并表项，执行 `tagLookUp`；否则标记 `m_isTagAccessDone`。
- **STAGE_3/4**：流水推进。
- **PIPE_DONE**：
  - 若需 tag 更新且非合并命中，执行 `tagUpdate`；单端口 tag 时设置 busy cycle（`m_tagUpdateDelay`）。
  - 未合并请求：尝试 `pushReqIntoLockTable`，成功则 `rdReqPreProcess`；失败则回退/取消到调度缓冲（`CANCELED` + `m_isRescheduled`）。
  - 若无法入队，按配置走 `bypassReqProcess`（doze bypass）或取消回调度缓冲。
  - 已合并请求：释放调度缓冲状态（`RELEASED`）。
  - 最后 `popReq` 出流水。

### 4.5 地址映射（`CoalesceBuf.cpp:2604-2787`）

- `getCoalesceBufferAddr(addr)`：按 `m_interleaveLogSize` 取 offset，按 `m_coalesceBufNum` 折叠高位，再右移 `m_cachelineLogSize`。
- `getCoalesceBufferId(addr)`：`getV200CobSuperPipeId(addr)`。
- `getCoalesceBufferRingPortIdx(addr)`：`getV200CobRingPortIdx(addr)`。
- `getCoalesceBufferPipeId(addr)`：`m_pipeInterleaveMode` 0-6：
  - 0：`getV200CobLocalPipeId(addr)`。
  - 1-4：地址位异或 + `ioPortId << 1`。
  - 5：`(addr >> interleaveLogSize) & 0x1 | (ioPortId << 1)`。
  - 6：`getV200L1p5LocalPipeIdRand(addr, m_totalPipeCnt/2) | (ioPortId << 1)`。
- `getCoalesceBufferSetId(addr)`：`m_setInterleaveMode` 0-5：
  - 0：按 `setLogCnt`、`setStartBit`、`xorLoopCnt` 做位异或。
  - 1/2：固定位异或公式（见源码）。
  - 3：`getV200L1p5LocalSetIdRand`。
  - 4：`(addr >> (interleaveLogSize+1)) & ((1<<localSetLogCnt)-1)`。
  - 5：`getV200CobLocalSetId`。
- `getCoalesceBufferChannel(addr)`：若 `m_topDieUseSnpChannelForReq`，按 `m_channelIntlvBit` 与 `xorStride` 选择 REQ/SNP 通道。
- `getCacheRamAddr(pReq)`：`{wayId, setId, pipeId, offset}` 拼接。
- `getCacheTgtPort(pReq)`：按 pipe 到 cache 端口映射。

### 4.6 异常与边界处理

- 锁表满：`p_lock_table_capacity=96`；`pushReqIntoLockTable` 失败时取消回调度缓冲。
- 合并表满：`p_coalesce_buffer_max_coalesce_number=10`。
- 调度缓冲满：`p_schedule_buffer_size=32`。
- 发送缓冲满：`p_tx_req_buf_capacity=8`。
- 旁路 FIFO 满：`p_bypass_fifo_size=2`。
- 冲突：`m_pCnflBufMgr` 处理 set/地址冲突（`checkAddrConflict`）。
- 超时（仓库事实）：
  - 锁表请求超时：`lockTableReqTimeoutCheck`（`CoalesceBufLockTable.cpp`），阈值 `p_lock_table_timeout_cycle=40000`。
  - 调度缓冲超时：`p_schd_buf_timeout_cycle=10000`。
  - doze 取消：`DOZE`/`SHORT_DOZE` 状态带 `m_cancelCounter`（`CoalesceBuf.cpp:1720-1722`、`1777`），阈值 8 / 1。
  - 冲突缓冲读请求超时：`p_cnfl_buf_rd_req_timeout_check_*`（周期 64，次数阈值 4）。
- 调度缓冲满策略：`p_schdbuf_full_policy=0` 时旁路、超时 `p_schdbuf_full_bypass_timeout=1000`；置 1 时反压 Ring。
- 断言：地址映射与端口映射中的 `assert` 需在外部实现中保留等价检查。

### 4.7 配置与扩展性

- 端口数、流水数、缓冲深度、合并数、tag 开关均可配置。
- 扩展聚合域需同步 `p_coalesce_domain_core_cnt` 与 Ring 拓扑。
- 地址映射模式（pipe/set interleave）需与 HHA/内存侧一致，否则聚合失效。

## 5. 性能对齐方案

### 5.1 性能目标与关键指标

| 指标 | 定义 | 依据 |
| --- | --- | --- |
| 带宽 | `p_bus_size_in_bit=512` × `2.5GHz` | 配置 |
| 延迟 | 流水级（4 级）+ 子模块延迟 | `p_local_pipeline_cnt=4` |
| 吞吐 | 每周期处理 flit 数 | 端口数、流水数 |
| 并发 | 在途请求数 | 调度缓冲 32、锁表 96、发送缓冲 8 |
| 聚合率 | 合并成功请求 / 总请求 | `m_totalCoalesceSuccReqCnt` / `m_totalCoalesceFailReqCnt` |
| 资源占用 | SRAM/FIFO 深度 | 配置参数 |

### 5.2 对齐依据与对比对象

- **对齐依据**：`coalesce_buffer.cfg` 与 `log/CoalesceLog/coalesce_*_perf.txt` 计数器。
- **对比对象**：
  - 外部 COC 的聚合率 vs ESL 的 `coalesce succ/fail` 计数。
  - 外部 COC 的吞吐 vs 512bit × 2.5GHz。
  - 外部 COC 的延迟 vs 4 级流水。

### 5.3 验证方法

1. **短仿真**：`csh run.csh 0 run [threads] [cycles]`。
2. **COC 性能日志**：`log/CoalesceLog/coalesce_*_perf.txt`：
   - tx/rx req/rsp/snp/dat 计数；
   - 64/128/256/512B 读写计数；
   - bypass/coalesce 带宽；
   - READ_SHARE/READ_ONCE/READ_NO_SNP/READ_UNIQUE；
   - WRITE_*、EVICT/WRITEBACK/CLEAN/MAKE_INVALID；
   - RETRY/PGRANT。
3. **Ring 日志**：验证 COC deviceType 流量。
4. **回归**：`basic_regression_test.sh`。
5. **基线**：仓库现有 `log/CoalesceLog/coalesce_*_perf.txt` 为短跑空载（current time 2000，各端口计数/带宽均为 0），只用于确认计数口径；性能比对需注入实际负载（**待确认**基线 workload）。

## 6. 实现风险、待确认问题与假设

### 风险

- **地址映射不一致**：pipe/set interleave 模式与 HHA/内存侧不一致会导致聚合失效或错误路由。
- **端口映射**：COC IO_PORT 与 3DIO src 端口、Ring 端口的索引必须一致。
- **聚合正确性**：合并请求的 sector 状态匹配（`reqRdSectorStateMatch` / `reqWrSectorStateMatch`）必须严格，否则数据错误。
- **tag 关闭**：`p_tag_enable=false` 时外部实现若启用 tag，会改变时序与行为。
- **超时/重试**：锁表超时与重试路径需与模型一致。

### 待确认

- COC 实际 SRAM 容量（配置仅给出深度/端口，未给出总容量）。
- CHI DAT 位宽与 `p_bus_size_in_bit=512` 的关系：配置另有 `p_dat_flit_throughput=2`（每周期 2 个 DAT flit）与 `p_bus_size_ratio=1`，对应关系**待确认**。
- 每 top die 的 COC 数量（Ring 配置为 16，日志中 COC ID 需核对）。
- `m_coalesceBufNum` 运行时取值来自 DAW `COALESCE_BUFFER` 条目的 `devCnt`（`Utility/TDaw.cpp:1842-1846`）；参考工程 `daw.cfg` 中无显式 `COALESCE_BUFFER` 条目，实际取值**待确认**（不影响 Ring 侧每 top die 16 个 COC 的结论）。
- 性能基线 workload 与目标数值。

### 假设

- 外部实现保持 CHI 四通道语义与 credit 流控。
- 配置沿用 `parameter_AI_top/coalesce_buffer.cfg`。
- 聚合域与 Ring 拓扑一致。

## 7. 源码/配置索引

- `esl/MODEL/TOP_DIE/COALESCE_BUFFER/include/CoalesceBuf.h`
- `esl/MODEL/TOP_DIE/COALESCE_BUFFER/src/CoalesceBuf.cpp`（构造 46-105、`initial` 227-326、`work_phase` 346-397、地址映射 2604-2787）
- `esl/MODEL/TOP_DIE/COALESCE_BUFFER/src/CoalesceBufPipeline.cpp`
- `esl/MODEL/TOP_DIE/COALESCE_BUFFER/include/CoalesceBufConfig.h`
- `esl/MODEL/TOP_DIE/COALESCE_BUFFER/include/CoalesceBufTableMgr.h`
- `esl/MODEL/TOP_DIE/COALESCE_BUFFER/include/CoalesceBufLockTable.h`
- `esl/MODEL/Ring/doc/ring_model_spec.md:720`
- `esl/MODEL/SoC_MP_1982/src/SoC.cpp:1114`
- `esl/TOP/top_Davinci/export_dv200_12top_2bot/parameter_AI_top/coalesce_buffer.cfg`
- `esl/TOP/top_Davinci/export_dv200_12top_2bot/parameter_AI_top/ring_cfg/manyring.csv`
- `log/CoalesceLog/coalesce_*_perf.txt`
