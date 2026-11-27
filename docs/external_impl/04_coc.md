# 04 COC（L1.5 Coalesce Buffer，周期精确）

> 依据：`esl/MODEL/TOP_DIE/COALESCE_BUFFER/`、`parameter_AI_top/coalesce_buffer.cfg`、`log/CoalesceLog/`。
> 拓扑/端口基线见 `01` §3.1；地址映射见 `09` §5。

## 1. 实现边界

**必须建模**

- 每 top die 8 个 `TCoalesceBuf` 实例，每个 2 个 ring port、1 个 IO port、4 个 cache port、4 条本地 pipe。
- CHI 四通道收发、credit、按端口/子通道的 DAT/REQ/SNP 限流。
- 调度缓冲 → 4 级流水 → 合并表/锁表/冲突缓冲/旁路 FIFO → 发送请求缓冲 → trans bus。
- 合并（coalesce）、锁表（lock table）、冲突、doze/bypass、超时/重试。
- 地址映射：`superPipe/localPipe/set/bank/channel`，产出 COC 实例、ring port、pipe、set、channel。

**不要求**

- tag 缓存语义：12top `p_tag_enable=false`，不得擅自开启。
- 逐 bit 复刻 SRAM 阵列；容量/深度/端口数按配置建模即可。
- DIDT 功耗细节；只保留计数接口。

## 2. 12top 实例与端口

| 项 | 值 | 依据 |
| --- | --- | --- |
| 实例数 | 96（8/top die） | `SoC.cpp:169-176`；`log/CoalesceLog` 96 份 |
| ring port | `0x40-0x4f`（16/die，2/实例） | `manyring.csv:29-54`；`coalesce_buffer.cfg:9-13` |
| IO port | `0x50-0x57`（8/die，1/实例） | `daw.cfg:69-70`；`coalesce_buffer.cfg:15` |
| cache port | 4/实例 | `coalesce_buffer.cfg:14` |
| 频率 | 2.5 GHz | `coalesce_buffer.cfg:1` |
| 子通道 | 1,2,1,2 | `coalesce_buffer.cfg:115` |
| 后端频比 | 2 | `coalesce_buffer.cfg:83` |
| 聚合域 CA port 数 | 20 | `coalesce_buffer.cfg:87`（`p_coalesce_domain_core_cnt`，与每 die 20 个 CA port 对齐） |

> 注意：旧文档“每 die 16 个 COC”是把 ring port 数当实例数。正确是 **8 实例/16 ring port**。

## 3. 对外接口

- CHI：`recvChiFlit()` / `sendChiFlit()` / `sendChiCredit()`，四通道 + 子通道。
- 端口类型：`RING_PORT`（接 top ring）、`IO_PORT`（接 3DIO）、`CACHE_PORT`（接核侧；第一版可由 AIC 流量源直接注入 COC）。
- 与 3DIO：IO port 与 3DIO src 端口 `setOppositePort`（`SoC_MD.cpp:961-998`）。
- 与 Ring：以 `COC` deviceType 接入，端口 `0x40-0x4f`。

## 4. 内部结构与周期行为

### 4.1 子模块

| 子模块 | 职责 |
| --- | --- |
| `m_decoder` | 地址→COC/port/pipe/set/channel |
| `m_pSchdBufMgr` | 调度缓冲（32） |
| `m_pCpipeMgr` | 4 级流水 |
| `m_pTagMgr` | tag（关闭） |
| `m_pLockTableMgr` | 锁表（96） |
| `m_pCoalesceTableMgr` | 合并表（最多 10 合并） |
| `m_pTxReqBufMgr` | 发送请求缓冲（8） |
| `m_pTransBusMgr` | 传输总线调度 |
| `m_pCnflBufMgr` | 冲突缓冲 |
| `m_pBypassFifoMgr` | 旁路 FIFO（2） |
| `m_pRetiredMgr` | 退休管理 |

### 4.2 每周期顺序

```
限流累加器衰减（DAT/REQ/SNP）
→ decode
→ schdBuf.tick / cnflBuf.tick / lockTable.tick
→ sendChiFlit
→ reqProcess / rspProcess / snpProcess / datProcess
→ sendChiCredit
→ transBusSchd
→ DIDT/perf
```

限流：每端口/子通道维护 `accum_bytes`，每周期减 `bytes_per_cycle`，发送时累加；超过阈值才允许发送。12top 打开 `rd_txreq_limit`（62 B/cycle，阈值 4096），关闭 `txdat_limit`（`coalesce_buffer.cfg:100-106`）。

### 4.3 流水

`PIPE_STAGE_1 → 2 → 3 → 4 → PIPE_DONE`（`p_local_pipeline_cnt=4`）：

1. 统计合并成功/失败。
2. tag 查找（关闭时跳过）。
3. 流水推进。
4. `PIPE_DONE`：tag 更新（关闭）→ 尝试入锁表 → 成功则读预处理；失败则旁路/doze 或退回调度缓冲；已合并请求释放槽位。

### 4.4 合并与锁表

- **完全匹配**：地址 + sector 范围完全一致 → 合并（`CoalesceBufCommon.cpp:541-592`）。
- **子集包含**：新请求 sector 完全落在已有 entry 内 → 合并。
- **同 line 不同 sector 扩展合并**：仓库未确证，作为开关 `coalesce_wr_sector_extend_en` 默认关闭（`11` O6）。
- 锁表条目按 `(addr, txn)` 跟踪；同 line 冲突进入 `ConflictBuf`/调度缓冲重试。
- `p_strict_order_en=true`：对可合并的不可缓存读，COC 在数据返回后额外回 `CompAck`（`CoalesceBufLockTable.cpp:252-256`）；外部模型可把 `CompAck` 计入完成事件，不要求 AIC 主动发送（`07` §4）。

### 4.5 doze / bypass / 超时

| 场景 | 行为 | 阈值 |
| --- | --- | --- |
| 锁表满 | doze/bypass | `p_doze_req_bypass_en=true`；cancel 8/1 周期 |
| 调度缓冲满 | bypass（默认） | `p_schdbuf_full_policy=0`，超时 1000 |
| 锁表请求超时 | 重试/退休 | 40000 周期 |
| 调度缓冲超时 | 重试 | 10000 周期 |
| 冲突缓冲读超时 | 丢弃/重试 | 周期 64、次数 4 |

### 4.6 REQ/SNP 通道复用

`p_top_use_snp_channel_for_req=true`：REQ 按 `bit10 ^ bit15 ^ bit20` 分到 REQ 或 SNP 子通道，REQ 下行带宽翻倍（`coalesce_buffer.cfg:7,48`；`09` §5.4）。实现必须按地址位选择通道，不能固定 REQ。

## 5. 地址映射（摘要）

完整公式见 `09` §5。COC 需要的输出：

| 字段 | 规则 |
| --- | --- |
| `coc_id` | `getV200CobSuperPipeId(addr)`，本 die 内 0..7（全局 0..95 见 `09` §5.2） |
| `ring_port` | `superPipe*2 + localPipe/2`，0..15 |
| `local_pipe` | 0..3；`(dmc&1) | (io_port<<1)`（`cob_intlv_vh_seperate=1`） |
| `local_bank` | `(symIdBA>>2)&1` |
| `local_set` | `getV200CobLocalSetId`，0..63（set mode 5） |
| `channel` | REQ/SNP，按 `bit10^bit15^bit20` |

`p_set_interleave_mode=5`、`p_pipe_interleave_mode=0`、`p_local_set_cnt=64`、`p_way_cnt=8`、`p_sector_cnt=4`（`coalesce_buffer.cfg:52-56`）。

## 6. 资源与延迟参数

| 参数 | 值 | 说明 |
| --- | --- | --- |
| `p_schedule_buffer_size` | 32 | 整 COC 共享 |
| `p_lock_table_capacity` | 96 | 本地计数，整 COC 共享 |
| `p_tx_req_buf_capacity` | 8 | |
| `p_bypass_fifo_size` | 2 | |
| `p_coalesce_buffer_max_coalesce_number` | 10 | |
| `p_cache_rd_lat` / `p_cache_wr_lat` | 9 / 1 | cache 端口延迟 |
| `p_rx_buffer_*_lat` | 1 | 上侧 RX |
| `p_tx_buffer_req/rsp/snp_lat` | 4 / 4 / 4 | 上侧 TX |
| `p_tx_buffer_dat_lat` | 1 | |
| `p_rx_*_buffer_size` | 5 | |
| `p_tx_req/rsp/snp/dat_buffer_size` | 4/3/4/1 | |
| `p_dat_flit_throughput` | 2 | ×512 bit = 128 B/cycle |
| `p_channel_interleave_bit` | 10 | |
| `p_tag_enable` | false | 不实现 tag |

## 7. 计数器与验收

`log/CoalesceLog/coalesce_*_perf.txt` 的口径：

- 每端口/子通道 tx/rx REQ/RSP/SNP/DAT flit 与字节。
- 64/128/256/512 B 读写计数。
- `coalesce/bypass` 带宽与请求数；`READ_SHARE/ONCE/NO_SNP/UNIQUE`；`WRITE_*`、`EVICT/WRITEBACK`、`RETRY/PGRANT`。
- no-credit、buf full、lock/conflict 计数。

验收：

1. 8 实例/die、16 ring port/8 IO port 映射与 `manyring.csv`/`daw.cfg` 一致。
2. 空载：credit 守恒，无死锁；`p_schdbuf_full_policy=0` 下不堵 RSP/DAT。
3. af01：COC 聚合率、REQ/SNP 通道分布、DAT 字节与 ESL 误差 ≤2%。
4. 同 line 不同 sector 的写：默认按“不扩展合并”实现，记录冲突数；开关打开后与 RTL 对照（O6）。

## 8. 源码/配置索引

- `esl/MODEL/TOP_DIE/COALESCE_BUFFER/include/{CoalesceBuf.h,CoalesceBufConfig.h,CoalesceBufTableMgr.h,CoalesceBufLockTable.h}`
- `src/{CoalesceBuf.cpp,CoalesceBufPipeline.cpp,CoalesceBufCommon.cpp,CoalesceBufLockTable.cpp,CoalesceBufConflictBuf.cpp}`
- `parameter_AI_top/coalesce_buffer.cfg`
- `parameter_AI_top/ring_cfg/{manyring.csv,port_coc.toml}`
- `log/CoalesceLog/`
