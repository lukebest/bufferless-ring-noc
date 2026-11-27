# 06 HHA 与 L2Buf（功能级 + 固定延迟/带宽）

> 依据：`parameter_AI_bottom/hha.conf`、`parameter_AI_bottom/L2Buf.csv`、`esl/MODEL/MATA/`、`esl/MODEL/L2Buffer/`、`SoC.cpp:1066-1146`。
> 本文是**简化模型规范**：保留功能语义、容量、队列/背压、固定延迟与带宽；不做逐周期 bank 调度、不做协议流水线、不做 DRAM 时序。

## 1. 实现边界

**必须建模**

- 188 个 HHA（94/bottom die），每个 HHA 拥有 3.75 MiB（3,932,160 B）L2 与 2 个 DMC 通道。
- CHI 四通道请求解析、读写事务、L2 tag/目录查找、命中/缺失判定、缺失分配与驱逐。
- 写合并（merge）、sector 粒度、HBM 256 B 行填充。
- 队列容量、credit/背压、固定延迟、带宽上限。
- 每个 HHA 绑定 1 个 L2Buf，经 4 条 direct-link CHI（bufferless）连接。

**不要求**

- `TL2Buf` 的 8 bank 逐周期仲裁、bank group 调度、pipe monitor、correlation buffer 的内部时序。
- HHA 的 5 级协议流水、`pipeline2`、lock table 的逐周期状态机。
- Snoop 目录/一致性：12top `p_device_attr_en=false`，`Snp*` 数据面不实现。
- SRAM 物理实现、ECC、压缩、MPAM/QoS 的精确调度（保留字段与计数）。
- DRAM 命令时序、bank/row/refresh（见 `08`）。

## 2. 12top 实例与连接

| 项 | 值 | 依据 |
| --- | --- | --- |
| HHA 实例 | 188（94/die0 + 94/die7） | `daw.cfg:41` `devCnt=188`；`log/HALog` 376 份 |
| L2Buf 实例 | 188（1/HHA） | `SoC.cpp:591-596` 创建；`SoC.cpp:1116-1122` 按 HHA 索引连接 |
| HHA ring port | 96/die（`0x200-0x25f`），实际 94 个设备 | `manyring.csv`；`01` A1 |
| HHA↔L2Buf | 4 条 direct-link CHI（L2Buf port1/2 读，port3/4 写/SNP/DAT） | `l2_bufferless_en true`；`SoC.cpp:1116-1122`；`TL2Config.cpp:57-70` |
| DMC/HHA | 2 | `mbridge_channels 2`；`hha.conf:467` |
| 频率 | HHA/L2Buf 1.8 GHz（bottom） | `TopologyAndIDMap.cfg:37,40` |
| L2 容量/HHA | 3.75 MiB（3,932,160 B） | `01` §5.1 |

> 连接方式：12top 打开 `l2_bufferless_en=true`（`parameter_AI_bottom/TopologyAndIDMap.cfg:80`），HHA 走 `SoC.cpp:1116-1122` 的 4 端口分支；L2Buf 共 5 个 CHI port（`s_chiPortCnt = m_l2BufNumPerPort + 4 = 5`），其中 port1/2 用于读、port3/4 用于写/SNP/DAT（`TL2Config.cpp:59-70`）。port0 预留给非 bufferless 模式，12top 未使用。
> 因此 HHA 的外部端口为 1 个 ring port + 4 个 L2Buf 端口；不要把 4 条链路合并成 1 条。

## 3. HHA 功能模型

### 3.1 地址归属

每个 HHA 覆盖 1/188 的地址空间；`haId` 与 `home_mem_die` 由 `09` §4 的 DAW 公式确定。HHA 只处理 `decode(pa).ha_id == 本实例` 的请求；跨 HHA 请求在 ring/3DIO 层已路由，不在 HHA 内转发。

### 3.2 目录与缓存

| 项 | 值 | 说明 |
| --- | --- | --- |
| L2 片数/HHA | 3 | `hha.conf:279` `p_l2_cnt_per_hha=3` |
| set/片 | 512 | `p_dirSetCntPerL2=512` |
| way/片 | 10 | `p_l2CacheDirWayCnt=10`、`p_l2CacheTagWayCnt=10` |
| line | 256 B | `p_sectorNumPerCacheLine=4` × 64 B |
| sector | 64 B，4 个/line | `p_sectorCacheEn=true` |
| 替换 | LRU（可配 RR/PLRU/FIFO） | `l2CacheReplaceStrategy=LRU` |
| 分配 | 读 miss 分配；写 miss 按 sector 分配，整行写不发 HBM 读 | `p_force_hit_l2_en=false`；`p_mata_to_l2_interleave_strategy=0` |
| 一致性 | 无 snoop；`p_device_attr_en=false` | `hha.conf:396` |

- **tag 模型**：每 line 一个 tag + 4 个 sector valid/dirty 位。读 64 B：对应 sector valid → hit；否则 miss 并按 256 B 行填充（`af01` 的 req256 即整行）。
- **slice 选择**：精确式为 `getDirSet(...) % 3`（`hha_common.cpp:4551`）；`09` §6.1 给出 `global_set` 的近似 hash，因此第一版用 `slice = global_set % 3`、片内按同一个 `global_set` 做 10-way 查找（O7）。`global_set` 是 0..511 的 set 号，包含 `haPipId`，不是简单 `(addr>>8)&0x1ff`。
- **写策略**：写命中更新 sector + dirty；写缺失分配 line；若一次写覆盖整行（256 B），不读 HBM；否则按缺失 sector 从 HBM 填充。
- **驱逐**：victim 为 dirty → 生成 256 B 写回 HBM；clean → 直接丢弃。写回计入 HBM 写字节。

### 3.3 队列与资源

| 资源 | 容量 | 依据 |
| --- | --- | --- |
| ingress buffer | 31 | `p_ingress_buf_depth=31` |
| protocol queue | 88 | `p_protocol_que_depth=88` |
| miss buffer | 88 | `p_miss_buf_capacity=88` |
| lock table | 192 | `p_lock_table_capacity=192` |
| data buffer | 256 | `p_datbuf_size=256` |
| req mem | 512 | `p_req_mem_size=512` |
| merge buffer | 62 链 | `p_merge_buffer_capacity=62` |
| cmd buffer high/low | 128 / 256 | `p_cmd_buf_{inter,extern}_{high,low}_capacity` |
| RX req/rsp/snp/dat | 10 / 13 / 10 / 13 | `p_rx_*_buffer_depth` |
| TX req/rsp/snp/dat | 17 / 16 / 16 / 20 | `p_tx_*_buffer_depth` |
| TX async buffer | 16 | `p_tx_*_async_buffer_size=16` |

简化模型中，这些队列按“每类事务占用 1 槽”实现；满时对上游 `canAccept=false`，不实现 RETRY/PCrdGrant（与 `02` §5.3 一致）。

### 3.4 固定延迟

所有延迟以 HHA 周期（1.8 GHz）计，可由配置覆盖。基准公式：

| 路径 | 公式 | 默认 |
| --- | --- | --- |
| ring→RX REQ | `p_req_lat_ring_to_rxReqBuf` | 9 |
| ring→RX DAT | `p_dat_lat_ring_to_rxDatBuf` | 2 |
| 协议流水 | `p_pipelineDepth + p_pipeline2_delay` | 5 + 12 = 17 |
| L2Buf 访问 | `l2_pipe_depth + bank busy` | 12 + 3 = 15 |
| direct-link（HHA↔L2Buf，读路径单程） | `p_tx_*_lat_direct_l2` | 5 |
| DMC→ifsky（miss 回填，跨时钟） | `p_dat_lat_dmc_to_ifsky` | 18 |
| 数据修正 | `p_hha_data_delay` | 2 |
| 读命中 | 9+17+15+5+2 | **48** |
| 写完成（RSP） | 9+17+5+1+2 | **34** |
| 读缺失 | 读命中 + HBM 延迟 + 填充 | 48 + `08` §3.2 |

> 上述是“可标定默认值”，不是 RTL 承诺值。实现必须把每一项做成配置项，并用 `10` 的 af01 平均延迟做一次校准（±15% 以内）。
> `l2_pipe_depth=12` 来自 `L2Buf.csv:61`；`p_pipelineDepth/p_pipeline2_delay` 来自 `hha.conf:343,407`。
> `p_tx_dat_lat_dmc_to_ifsky=18` 是 DMC→ifsky 的跨时钟延迟；若简化模型把 HBM 回填直接注入 L2Buf，则用 `p_tx_dat_lat_direct_l2=5` 替代，二者不要叠加。

### 3.5 事务语义

| 请求 | 行为 |
| --- | --- |
| `ReadShared/ReadUnique/ReadClean/ReadOnce` | 查 L2；hit 返回 `CompData`；miss 读 HBM 256 B 行并分配，再返回请求的 sector |
| `ReadNoSnp/ReadNoSnpSep` | 同上，但不产生 snoop；`Sep` 允许 RSP 与 DAT 分离 |
| `WriteUnique/WriteNoSnp/WriteNoSnpPtl` | 写入 merge buffer；整行写直接分配/dirty，不读 HBM；部分写 miss 先填充 |
| `WriteBack/WriteClean` | 直接更新/清理 L2；dirty victim 写回 HBM |
| 原子 | `af01 atomic=0`，第一版返回 `Comp` 并不做 ALU；保留 opcode 解析 |

- 读数据按 `dbid`/`txnid` 关联，允许乱序返回。
- `CompDBIDResp` 与写数据配对；`DBIDResp` 只在需要单独授权时使用。
- 无 snoop 意味着不产生 `Snp*`；若收到 SNP，记录错误计数并丢弃。

## 4. L2Buf 功能模型

### 4.1 结构与服务率

| 项 | 值 | 依据 |
| --- | --- | --- |
| bank 数 | 8 | `L2Buf.csv` `bank_cnt=8` |
| bank group | 2 | `bank_group_cnt=2` |
| bank 宽度 | 64 B | `bank_log_size=6` |
| bank 频比 | 3（L2Buf 周期/bank 周期） | `bank_frequency_ratio=3` |
| bank 冲突 | 开 | `bank_conflict_en=true` |
| bank 交织 | 开 | `bank_interleave_en=true` |
| 调度 | RR | `bank_schd_strategy=0` |
| CHI 位宽 | 512 bit，最大请求 256 B | `bus_width=512`、`max_req_size=256` |
| 子通道 | 1/2/1/2 | `sub_port_cnt_list` |

**服务率**：每个 bank 每 3 个 L2Buf 周期可服务 1 次 64 B 访问；8 bank 聚合 `8/3 × 64 B = 170.7 B/cycle`。读侧有 2 条 direct-link（port1/2），每条 DAT 2 子通道 × 64 B = 128 B/cycle，合计 256 B/cycle，不构成瓶颈。有效上限取 bank 侧：

```
read_service_B_per_cycle = min(8/3 * 64, 2 * 128) = 170.7 B/cycle   # @1.8 GHz ≈307 GB/s（L2Buf 内部，不是 HBM 通道）
```

实际每 HHA 还被 2 个 DMC 的 76.8 GB/s 限制（`08`），因此 L2Buf 不是系统瓶颈。

### 4.2 队列与流水

| 资源 | 容量/值 | 依据 |
| --- | --- | --- |
| req FIFO | 64 | `req_fifo_capacity=64` |
| 高 QoS req FIFO | 16 | `high_qos_req_fifo_capacity=16` |
| SNP FIFO | 64 | `snp_fifo_capacity=64` |
| mix queue | 64 | `mix_queue_capacity=64` |
| merge buffer | 32（cache 16） | `merge_buffer_capacity=32`、`merge_buffer_cache_capacity=16` |
| RX DAT buffer | 512 | `rx_dat_buf_capacity=512` |
| TX DAT buffer | 13 | `tx_dat_buf_capacity=13` |
| TX RSP buffer | 2 | `tx_rsp_buf_capacity=2` |
| 读 bank buffer | 4 | `rd_buf_depth=4` |
| L2 流水深度 | 12 | `l2_pipe_depth=12` |
| 写缓冲延迟 | 5 | `l2_wr_buf_latency=5` |

简化实现：

1. 请求入 `req_fifo`（或高 QoS 队列），按 bank 号做 RR 选择。
2. 每 bank 维护 `busy_until`；同 bank 3 周期内再次访问视为冲突，排队等待。
3. 读在 `l2_pipe_depth` 后返回；写经 `l2_wr_buf_latency` 后提交。
4. 同 line 的多个写请求在 merge buffer 内合并；合并后最多 256 B 一次写出。

### 4.3 与 HHA 的 direct-link

- **4 条独立 CHI 链路**（bufferless 模式）：
  - L2Buf port1/2 ↔ HHA：读请求/读数据通路；
  - L2Buf port3/4 ↔ HHA：写请求、SNP、DAT 通路。
- 每条链路仍是完整 CHI，承载四通道；子通道 1/2/1/2。简化实现可把同组两条链路视为 2 个并行 server。
- 延迟：HHA→L2Buf 5 周期（`p_tx_*_lat_direct_l2=5`）；L2Buf→HHA 的 RX 侧 0（`p_rx_*_lat_direct_l2=0`）。同一事务只计一次单向 5，不要双向叠加。
- credit：每 port/通道 8（`TL2Config::s_chiCreditCnt=8`）+ 子通道；credit 归还延迟 1 周期。
- 队列满 → `canAccept=false`；不丢请求。

## 5. 与 HBM 的接口

| 项 | 值 | 依据 |
| --- | --- | --- |
| DMC/HHA | 2 | `mbridge_channels 2` |
| DMC 数据宽度 | 256 bit | `p_dmcDatBusWidthInBit=256` |
| DMC burst | 32 B | `p_dmcBusrtSizeInByte=32` |
| 每次命令 | `p_ddr_acc_len=8` × 32 B = 256 B | `hha.conf:468` |
| HBM 访问粒度 | 256 B（行） | `AF01_L2_REPORT.md` §4 |
| 每 HHA DRAM 带宽 | 2 × 38.4 = 76.8 GB/s | `01` §5.2 |

- 读缺失：HHA 向所属 DMC 发 256 B 读；DMC 返回 4 个 64 B sector，HHA 按需填充。
- 写回：dirty victim 以 256 B 写 DMC；部分 sector 写用 byte enable。
- DMC 选择与地址映射见 `09` §6.3；HBM 时序不在本模块实现。

## 6. 计数器与验收

计数器（与 `log/HALog`、`log/L2Log` 对应）：

| 计数器 | 口径 |
| --- | --- |
| `req[ch]`, `rsp[ch]`, `dat[ch]` | 每 HHA/通道 flit 与字节 |
| `tag_hit`, `dir_hit`, `miss` | 与 `HA_*_state.txt` 的 `Pipeline sum` 一致 |
| `merge_count`, `merge_bytes` | 写合并 |
| `evict_clean`, `evict_dirty` | 驱逐 |
| `hbm_rd_256B`, `hbm_wr_256B` | 256 B 行访问 |
| `queue_full_cycles` | ingress/lock/miss/datbuf |
| `latency_hist` | 请求入队→完成 |

验收（`10`）：

1. 实例/端口：188 HHA、188 L2Buf、2 DMC/HHA，端口与 `daw.cfg` 一致。
2. 空载：所有请求都有 `Comp`/`CompData`；无丢包、无重复；credit 守恒。
3. af01：HBM 读 423,360 × 256 B（±1%）、写 9,227 × 256 B（±2%）、L2 命中率 0.018%（±0.05 个百分点）。
4. 延迟：平均读延迟与 ESL 差 ≤15%；p95 差 ≤20%。

## 7. 源码/配置索引

- `esl/MODEL/MATA/{hha_top.cpp,hha_core.cpp,hha_common.cpp,hha_top.h,hha_core.h,hha_common.h}`（该目录为平铺结构，无 `include/src`）
- `esl/MODEL/L2Buffer/include/{TL2Buf.h,TL2Config.h,TL2TxnMgr.h}`；`src/{TL2Buf.cpp,TL2Config.cpp,TL2TxnMgr.cpp}`
- `parameter_AI_bottom/hha.conf:121,155-157,196,219,240-276,279,316-327,367-369,396,416,446-467,594,604,611,621,674`
- `parameter_AI_bottom/L2Buf.csv:12-14,17-31,33-48,50-60`
- `parameter_AI_bottom/TopologyAndIDMap.cfg:20,37,40,79,82,107-108`
- `esl/MODEL/SoC_MP_1982/src/SoC.cpp:526-596,1066-1146`
- `esl/MODEL/chi_interface/src/chi_common.cpp:444,559,606,1127-1131`
- `AF01_L2_REPORT.md`；`log/{HALog,L2Log}`
