# 07 L2Buffer（L2 缓冲）：外部实现方案

> English version: `07_l2buffer_en.md`

> 英文版：`07_l2buffer_en.md`（章节编号一一对应）。
>
> 本文是 `01_buffer_hierarchy.md` 中 L2Buffer 一节的独立展开。`01` 把 L2Buffer、L3TAG、L4DAT、SLLC 放在同一篇里横向对比；
> 本文只针对 L2Buffer，给出可据以实现与替换的粒度。两者冲突时以本文为准（依据见 §7 下的「与 01 的差异」小节）。

## 1. 文档定位与证据分级

本文覆盖 DV200 的 **L2Buffer**：`esl/MODEL/L2Buffer/` 下的 `L2_Buf::TL2BufTop` 与 `L2_Buf::TL2Bufless`
（以及同一工程里的 `TL2Buf`、`TL2TxnMgr` 等构件），目标是把 L2Buffer 替换为外部 RTL / 第三方 IP / 行为模型。

不在本文范围：

- **tag / directory / snoop 决策**：在 HHA 侧，见 `02_ha_node.md`。L2Buffer 只是"数据落脚点"，不清楚一致性状态；
  它收到的 SNP 由 HHA 生成，它只按 opcode 执行读/写。
- **L1.5 COC**：见 `03_coc_coalesce_buffer.md`。
- **L3TAG / L4DAT**：CPU 侧 LLC，见 `01_buffer_hierarchy.md` §3、§4；参考工程 `l3_cache_ca_en=false`，本导出不实例化。
- **SLLC（跨 die 链路）**：见 `01_buffer_hierarchy.md` 与 `esl/MODEL/SLLC/doc/sllc_model_spec.md`。
- **`L2Buffer_3DSRAM`**：`L2_BUFFER_3DSRAM` 宏控制的可选变体，参考工程未启用；本文只在 §3.3 / §4.6 提到其参数入口。

证据分级：

- **仓库事实**：代码、配置、日志中可直接核对的内容，给出 `文件:行号`。
- **外部实现建议**：为替换实现给出的工程建议（推断），不表示仓库已有实现。
- **待确认**：现有代码/配置不足以确定的项。

配置数值取自 `esl/TOP/top_Davinci/export_dv200_12top_2bot/`；不同导出工程可能不同（如 `parameter_base/L2Buf.csv` 的
`bus_width=1024`、`bank_frequency_ratio=4`、`bank_group_cnt=4` 与 `parameter_AI_bottom/` 下的值不同）。

## 2. 模块职责、实现边界与集成依赖

### 2.1 职责

参考工程 `AI_BOTTOM_DIE` 上，每个 HHA 通过 **direct-link** 独占一个 L2Buffer 实例（`direct_link_l2_cnt 1`）。
L2Buffer 站在 HHA 与 NoC 之间——注意，它**不是** ring 上的节点：它没有在 `manyring.csv` 里注册 NI，
环上只出现 96 个 HA 端口（`parameter_AI_bottom/ring_cfg/manyring.csv`）。

| 职责 | 说明 | 依据 |
| --- | --- | --- |
| 写数据暂存与合并 | 收 HHA 下发的写数据（`flit_l2merge_type==1`），按 line 合并成 SRAM 写 | `TL2Buf.cpp:1539` |
| 读数据回填 | 收 HHA 的 `SNP_ONCE` / `SNP_ONCE_FWD`（从内存取数），按 bank 读出、经 pipe 返回 HHA | `TL2Buf.cpp:1521`、`:1807` |
| bank 调度 | 8 bank × 2 group，地址 interleave 到 bank，读写仲裁（RR 或写优先） | `TL2Buf.cpp:1934`、`:2472` |
| 事务管理与 QoS | txn 容量 = `mix_queue_capacity`，retry / pgrant 机制、请求冲突检测 | `TL2TxnMgr.cpp:24` |
| credit 流控 | 对 REQ/RSP/SNP/DAT 各自维护可用 seat，按每周期回 credit | `TL2Buf.cpp:1713` |
| 统计与 PMU | 收发计数、bank 成功/失败、带宽窗口 | `TL2Common.h:169`、`:299` |

| 边界 | 说明 |
| --- | --- |
| 不做 | tag/dir 查找、snoop 发起、一致性与 home 映射（全部在 HHA） |
| 不做 | 地址翻译（SMMU/DAW 在上游完成） |
| 不做 | 到 DRAM 的调度（HHA → `TDdrInt` → HBM，见 `05_memory_subsystem.md`） |
| 不对外 | 没有 ring 端口、没有 NI；只通过 direct-link 的 CHI 端口与 HHA 相连 |

### 2.2 实现边界

- **接口边界**：对 HHA 是一组 CHI 端口（每实例 4 个口，子端口口径见 §3.1、端口绑定见 §3.2），带 credit；
  对内没有对外可见的中间接口。
- **数据边界**：只缓存"已经在 L2 的数据"以及"即将写回 L2 的数据"；被逐出（evict）或回填（refill）的流量都通过 HHA。
- **时间边界**：L2Buffer 自身按 `l2b_clk_frequency`（参考工程 1.8GHz）推进，与 NoC 同频（`l2_to_ring_frequency_ratio 1`）；
  bank 侧按 `bank_frequency_ratio` 细分调度（参考工程 3）。

### 2.3 外部实现方式与集成依赖

**外部实现建议**：按"SRAM 阵列 + 输入队列 + bank 调度器 + 回包通路"四段实现。

1. 入口：四通道接收缓冲（REQ/SNP 进 FIFO，DAT 进 rx 数据缓冲），带 `rx_async_latency`。
2. 事务层：请求/SNP 进入 txn 表，做冲突与顺序检查，产生 SRAM 命令。
3. bank 层：`peekAddrBank()` 的地址映射 + 每 group 独立仲裁 + 冲突检测。
4. 出口：读数据进 pipe FIFO（深度 `l2_pipe_depth`），经 correlation buffer 关联 SNP 后回 HHA；写完成回 wr rsp。

**集成依赖**：

| 依赖 | 内容 | 依据 |
| --- | --- | --- |
| HHA direct-link | 端口号绑定：HHA 端口 `chiPortCntPerHha + 4*l2id + 0..3` 对应 L2Buf 端口 `l2buf_per_port + 0..3` | `SoC.cpp:1114-1120` |
| 端口数 | `s_chiPortCnt = l2BufNumPerPort + 4`（bufferless 模式）；参考工程 `l2buf_per_port 0` → 每实例 4 个 CHI 端口 | `TL2Config.cpp:56-70`；`TopologyAndIDMap.cfg:107` |
| 实例数 | `m_l2BufNum` 来自 DAW 的 `G_L2` 条目（`devCnt=188`）；`TL2BufTop` 再按 `domainNum/memDieNum` 均分 | `daw.cfg:40`；`TL2BufTop.cpp:34-52` |
| 时钟 | `l2b_clk_frequency 1.8`；bank 调度按 `bank_frequency_ratio 3` 细分 | `TopologyAndIDMap.cfg:40`；`L2Buf.csv` |
| 地址 interleave | `interleave_log_size 9` + `buffer_multiple_interleave_log_size 0` | `TopologyAndIDMap.cfg:176`；`daw.cfg:7` |
| 配置复位 | 构造时由 `TL2BufTop` 创建全部实例；没有独立 reset 握手，靠 `initial_ports()` 与各队列构造 | `TL2Buf.cpp:1329` |

## 3. 对外接口

### 3.1 CHI 接口

`TL2Bufless` 每个 CHI 端口只用一个子端口集：`sub_port_cnt_list = 1 2 1 2`（REQ/RSP/SNP/DAT），
但 L2Buffer 侧只用到其中 **每个通道第 0 个子端口**：

- SNP 接收：断言 `subPortId == 0`，且 opcode 只能是 `SNP_ONCE` / `SNP_ONCE_FWD`（`TL2Buf.cpp:1511-1521`）。
- DAT 接收：按 `m_chiPortSubPortCntList[DAT]` 轮询，但每个实例的 bufferless 端口只有 1 个 dat 子通道有效。
- RSP / REQ 发送：`sendChiFlit()` 依次走 `txHaDat → txNocDat → txHaRdRsp → txHaWrRsp`（`TL2Buf.cpp:1559-1566`）。

⚠️ **待确认**：在 bufferless direct-link 模式下，RSP 的 2 个子端口如何被使用（代码里只看到按端口轮询、未见子端口分流）。
外部实现若只做 1:1 对应，需要先和 HHA 侧确认 RSP 子端口的握手口径。

### 3.2 端口拓扑（参考工程）

```
                     TL2BufTop  (L2Buf_<die>)
                          │  m_l2BufVec[i] : TL2Bufless
          ┌───────────────┴───────────────┐
     port 0  port 1  port 2  port 3        （l2buf_per_port=0 起编号）
        │       │       │       │
        │       │       │       └── HHA direct-link 端口 chiPortCntPerHha + 4*l2id + 3
        │       │       └────────── HHA direct-link 端口 chiPortCntPerHha + 4*l2id + 2
        │       └────────────────── HHA direct-link 端口 chiPortCntPerHha + 4*l2id + 1
        └────────────────────────── HHA direct-link 端口 chiPortCntPerHha + 4*l2id + 0
```

每个 HHA：1 个 ring 端口（`HA` 类型，挂 ring）+ 4 个到 L2Buf 的 direct-link 端口（`SoC.cpp:1097-1120`）。

### 3.3 参数（`parameter_AI_bottom/L2Buf.csv`）

| 参数 | 值 | 含义 |
| --- | --- | --- |
| `bus_width` | 512 | 内部数据位宽（bit）= 64 B/flit |
| `max_req_size` | 256 | 单请求最大字节数 |
| `sub_port_cnt_list` | `1 2 1 2` | REQ/RSP/SNP/DAT 子端口数（见 §3.1 说明） |
| `bank_frequency_ratio` | 3 | bank 调度相对 L2 时钟的倍率 |
| `bank_log_size` | 6 | bank 内地址位数（64 B） |
| `bank_cnt` | 8 | 物理 bank 数（`m_phyBankCnt`） |
| `bank_group_cnt` | 2 | bank group 数 |
| `bank_intlv_correlate_pq_en` | true | 是否用 pq 相关的 interleave（`m_bankIntlvCorPq`） |
| `bank_conflict_en` | true | 是否做 bank 冲突检测 |
| `bank_schd_strategy` | 0 | 0: RR（读写冲突时交替）；1: 写优先 |
| `bank_group_schd_en` | false | group 级调度（本工程关闭） |
| `req_fifo_capacity` | 64 | REQ FIFO 深度 |
| `high_qos_req_fifo_capacity` / `high_qos_threshold` | 16 / 16 | 高优先级 REQ 预留 |
| `snp_fifo_capacity` | 64 | SNP FIFO 深度 |
| `mix_queue_capacity` | 64 | txn 容量（`TL2TxnMgr` 的 `m_capacity`） |
| `reserve_max_cnt` / `retry_threshold` / `pgrant_threshold` | 16 / 3 / 3 | retry/pgrant 阈值 |
| `merge_buffer_capacity` | 32 | 合并缓冲容量 |
| `merge_buffer_cache_enable` / `merge_buffer_cache_capacity` | false / 16 | 合并缓存开关与容量 |
| `rx_dat_buf_capacity` | 512 | 接收数据缓冲深度（flit） |
| `tx_dat_buf_capacity` | 13 | 发送数据缓冲深度（12 流水 + 异步） |
| `tx_rsp_buf_capacity` | 2 | bufferless 反压 RSP 缓冲 |
| `rx_async_latency` | 0 | 接收异步延迟 |
| `l2_wr_buf_latency` | 5 | 写缓冲延迟 |
| `l2_pipe_depth` | 12 | 读 pipe 深度 |
| `rd_buf_depth` | 4 | 读缓冲深度（`0` 时直接 `rdDispatch`） |
| `correlation_buffer_capacity` | 10 | 关联缓冲容量 |
| `l2_compression_enable` | false | 压缩开关（需与 `hha.conf` 同步） |
| `l2_compression_latency` / `l2_decompression_latency` | 10 / 10 | 压缩/解压延迟（周期） |
| `l2_master_qos_level_num` / `l2_mata_qos_level_num` | 16 / 8 | 主设备/HA 侧 QoS 级别 |
| `l2_pgrant_qos_wrr_ratio` / `l2_low_retry_qos_threshold` | `1:1` / 16 | pgrant 与 retry 的 QoS 配比 |
| `level1_bank_log_size` / `level1_bank_cnt` | 9 / 2 | 3DSRAM 变体的一级 bank（本工程不用） |

### 3.4 时序/握手

- **CHI flit 握手 + credit**：四通道独立 credit，L2Buffer 每周期把释放的 seat 回给 HHA（`sendCredit()`）。
- **时钟**：`tick()` 内先 `recvChiFlit()`，再按 `m_l2bufPeriod` 追 `sendChiFlit()` / `sendCredit()`，最后按 `l2BufPeriod` 推进 bank 流水。
- **顺序**：先收后发；`sendChiFlit()` 先于 `sendCredit()`。外部实现必须保持这个顺序，否则同周期插入的行为会不同。
- **bank 侧**：`bank_frequency_ratio` 倍频下，每 l2b cycle 最多选 1 个 bank 命令/group（`schdSram()`）。

### 3.5 上下游

- 上游：HHA（direct-link）。HHA 产生 `SNP_ONCE[_FWD]` 读 L2、下发写数据；L2 回 `CompData`/`CopyBackData` 与 wr rsp。
- 下游：无。L2Buffer 不回 HHA 之外的任何节点。
- 数据面：写入 → 合并 → bank 写；读 → bank 读 → pipe → correlation buffer → 回 HHA。

## 4. 内部结构与关键处理流程

### 4.1 顶层结构

| 层 | 类 | 说明 | 依据 |
| --- | --- | --- | --- |
| 顶层容器 | `TL2BufTop` | 持有 `m_l2BufVec`（`TL2Bufless*`）；`work_phase()` 只推进时钟与日志 | `TL2BufTop.cpp:21`、`:54` |
| 单实例 | `TL2Bufless` | direct-link 路径上真正运行的 L2 实例（参考工程全部是这一类） | `TL2Buf.cpp:1329` |
| 事务层 | `TL2TxnMgr` | txn 表、write/merge buffer、retry/pgrant、读写冲突 | `TL2TxnMgr.cpp:24` |
| 单 txn | `TL2Txn` | 一条 CHI 事务的状态、bank 位图、`txDatRob` 列表 | `TL2Txn.cpp:296` |
| 跨 bank 缓冲 | `TL2XbarBuf` | 写数据按 bank 排序后分发 | `TL2Buf.cpp:1867` |
| 读缓冲 | `TL2RdBuf` | `rd_buf_depth > 0` 时承接读请求 | `TL2Buf.cpp:1916` |
| 流水监控 | `TPipeMonitor` / `TL2CorrelationBufMgr` | 按 group 跟踪 pipe 内 SNP，做相关性匹配 | `TL2Buf.cpp:1385-1396` |

> ⚠️ **`TL2Buf` 类存在但不被 SoC 实例化**：`SoC.cpp:844` 只创建 `TL2BufTop`；`TL2BufTop` 只创建 `TL2Bufless`。
> 外部实现可以忽略 `TL2Buf` 的队列路径（`TL2Buf::work_phase`），但它能作为"带 REQ/SNP FIFO + 独立 credit 计数"的参考实现。

### 4.2 构造与初始化

- `TL2BufTop`：读配置 → 按 `domainNum/memDieNum` 决定实例数 → 逐实例 `new TL2Bufless`（`TL2BufTop.cpp:36-52`）。
- `TL2Bufless`：`initial_ports(s_chiPortCnt, 0, sub_port_cnt_list)`；credit seat 初值 `s_chiCreditCnt=8`
  （SNP/DAT 为 `rx_async_latency + 3`）；按 `bankGroupCnt` 创建 pipe FIFO、pipe monitor、correlation buffer
  （`TL2Buf.cpp:1330-1397`）与收发 buffer（`:1388-1397`）。
- 哪个端口收 SNP / DAT：由 `m_bflsRxSnpPortId` / `m_bflsRxDatPortId` 指定（bufferless 模式下是最后 2 个端口，
  `TL2Config.cpp:63-68`），再由 `getGroupIdByPortId()` 落到 bank group。

### 4.3 `work_phase()`（`TL2Buf.cpp:1461-1496`）

```text
recvChiFlit()                       # 先收：HA 侧 SNP 与 DAT
while (socTime > m_nocIntfFlitTime): # 追赶 l2buf 周期
    m_nocIntfFlitTime += m_l2bufPeriod
    sendChiFlit()                   # txHaDat / txNocDat / txHaRdRsp / txHaWrRsp
while (socTime > m_nocIntfCreditTime):
    m_nocIntfCreditTime += m_l2bufPeriod
    sendCredit()                    # 四通道回 credit
while (socTime > m_l2BufTime):
    tick()                          # 各队列/pipe/monitor 推进
    mergeWrTask()                   # TL2XbarBuf 取就绪写项
    rdBufPush()                     # 读请求进 rdBuf
    dispatchTaskBank()              # wrDispatch + rdDispatch（按 bank）
    schdSram()                      # 每 group 选 1 读 + 1 写候选
    schdPipeTxHaDat()               # pipe → HHA 的数据发送
    logInterval()                   # 计数累计
```

### 4.4 子流程

| 流程 | 位置 | 要点 |
| --- | --- | --- |
| 写合并 | `TL2TxnMgr` merge buffer | `flit_l2merge_type==1` 的 DAT 按 line 合并，`merge_buffer_capacity=32` |
| 写分发 | `TL2XbarBuf::wrDispatch()`（`TL2Buf.cpp:1867`） | 每个 bank 的候选只允许 1 个；失败计入 `wrBankDispatchFailCnt` |
| 读分发 | `rdDispatch()`（`:1807`） | 先做 SNP 相关性匹配（命中 pipe 则不重复读），否则按地址落 bank |
| bank 仲裁 | `schdSram()`（`:1934`） | 每 group：写候选受 `txRspBufCapacity` 限制；读候选受 pipe 是否满限制；读写同 bank 冲突按 `bank_schd_strategy` 处理 |
| 地址→bank | `peekAddrBank()`（`:2472`） | pq interleave + 位异或哈希；`bankIntlvCorPq=false` 时退化为固定位异或 |
| 写完成 | `schdWrSramSucc()` / `sendWrRspToHha()` | 写 SRAM 成功后向 HHA 回 wr rsp |
| 读完成 | `schdRdSramSucc()` / `handleRdDone()` / `handleRdFwdDone()` | 读结果进 pipe，再由 `schdPipeTxHaDat()` 发出 |
| 回包 | `txHaDat()` / `txNocDat()` / `txHaRdRsp()` / `txHaWrRsp()` | 各自受 credit 与 buffer 满限制，对应 `*NocreditCnt` / `*FullCnt` 计数 |

### 4.5 异常与边界处理

| 情况 | 行为 | 可观测计数 |
| --- | --- | --- |
| credit 不足 | 停止发送该通道，等待回 credit | `m_txHaDatNocreditCnt`、`m_txNocDatNocreditCnt` |
| 发送缓冲满 | 暂停从对应 buffer 取数 | `m_txHaDatFullCnt`、`m_txNocDatFullCnt` |
| bank 已占用 | 该 bank 本周期不调度 | `rdBankDispatchFailCnt` / `wrBankDispatchFailCnt` |
| REQ/SNP FIFO 满 | 反压上游（不回 credit） | `reqFifoFullCnt` / `snpFifoFullCnt` |
| txn 表满 | 拒绝新请求 / 触发 retry | `m_accumTxnReserveCnt`、`sendRetryCnt` |
| 请求过大 | `max_req_size=256` 限制，超长需上游拆分（**待确认**由 CHI 层还是 HHA 拆分） | — |
| 压缩 | `l2_compression_enable=false` 时旁路；开启后按 10/10 周期计入延迟，且必须与 HHA 的压缩元数据一致 | — |

### 4.6 配置与扩展性

- **容量**：`bank_cnt`、`bank_group_cnt`、`bank_log_size` 决定容量与映射；扩大时需同步 bank interleave 与 HHA 地址映射。
- **并发**：`mix_queue_capacity`（txn 数）是并发上限；`rx_dat_buf_capacity` 是数据吞入上限；两者要一起调，否则会在另一侧打满。
- **实例数**：`m_l2BufNum` 来自 DAW 的 `G_L2` 条目；增加实例数要成比例增加 HHA direct-link 端口（`4*N`）。
- **NUMA 亲和**：`numa_l2buffer_local_en` 打开时，`checkNumaReq()` 会校验请求的 `srcid` 所属 AIC cluster 与该 L2Buf 所属 cluster 一致
  （`TL2Buf.cpp:568-590`）；参考工程关闭。
- **3DSRAM 变体**：`L2_BUFFER_3DSRAM` 宏 + `level1_bank_*` 参数；本工程不要依赖它。

## 5. 性能对齐方案

### 5.1 性能目标与关键指标

| 指标 | 定义 | 参考值 / 公式 |
| --- | --- | --- |
| 名义带宽 | `bus_width/8 × l2b 频率 × 每周期 flit 数` | `512/8 B × 1.8 GHz = 115.2 GB/s`（每实例、单向） |
| 每周期 bank 命令 | 每 group 每 l2b cycle 最多 1 读 + 1 写 | `schdSram()` 结构决定 |
| 读延迟 | `rx_async_latency + bank 访问 + l2_pipe_depth + correlation` | `0 + ? + 12 + ?`（bank 访问周期**待确认**） |
| 写延迟 | `l2_wr_buf_latency(5) + 合并等待 + bank 写` | `merge_buffer_cache_retire_threshold=128` 只影响 cache 失效 |
| 并发 | txn 数 + 数据缓冲 | `mix_queue_capacity=64`、`rxDatBuf=512`、`txDatBuf=13` |
| 资源 | bank 阵列 / pipe / FIFO | `8 bank / 2 group / pipe 12 / rd_buf 4 / corr 10` |

注意：上述数字是**模型参数**，不是实测值。仓库现有日志来自空载/短跑，带宽与大部分计数为 0（见 `README.md`），
不能作为性能目标。

**本次实测状态**（外部复刻用来校准"能不能采到数"）：在 `/tmp` 的拷贝里用 `sim 2500` 跑参考工程
（`case/top.toml` 实际仍解析到 af01，120 个 block 在 cycle 681 启动），干净退出并打印
`whole system exit at cycles : 2500`；`log/L2Log/` 下 **378 个**文件（`L2Buf_0_0_0TOP_state.txt`、
每个实例的 `_state.txt` / `_debug.txt` 成对出现），但 `L2Buf_0_0_0_0_state.txt` 只写了 `Current Time:1000`
这一个窗口，所有 `Total/Interval` 计数为 0。

由此得出两条实现约束：

- **日志窗口**：`log_interval_cycle=1000`（`parameter_base/log_config.toml:99`）同时用作 `TL2Bufless::logInterval()`
  的窗口判断（`TL2Buf.cpp:2518`）和 `getStringOfStats` 的统计周期；`sim` 周期数小于 1000 时 `log/` 里文件存在但为空。
- **计数来源**：af01 在 2500 周期内没有让 L2Buffer 收到 CHI 事务，说明该 case 的访存尚未进入 HHA→L2 路径；
  外部实现做计数对齐时，必须选一个能让 L2 产生读写流量的 case，否则两边都是 0、无法区分对错（**待确认**哪个 case 最先打到 L2）。

### 5.2 对齐依据与对比对象

- **对齐依据**：`parameter_AI_bottom/L2Buf.csv` 与 `log/L2Log/L2Buf_*_state.txt` 的计数口径。
- **对比对象**：

| 对比项 | ESL 侧基线 | 外部实现对齐点 |
| --- | --- | --- |
| bank 吞吐 | `bank_frequency_ratio=3`、每 group 1 读 1 写 | 外部 RTL 的 bank 命令/周期与仲裁公平性 |
| 读延迟 | `l2_pipe_depth=12` + pipe monitor | 从 SNP 进入 L2 到 DAT 发出的最小/典型周期 |
| 写合并效果 | `merge_buffer_capacity=32` | 同地址/同 line 的写合并率 |
| 反压行为 | credit 8 seat + `tx_*_buf_capacity` | credit 回还节奏与缓冲满时的暂停位置 |
| 冲突率 | `rdBankDispatchFailCnt` / `wrBankDispatchFailCnt` | 同 workload 下的失败次数应同量级 |

### 5.3 验证方法

1. **单元级**：以 `TL2Bufless` 为唯一实例，固定 `SocCfg`，在模块内用 `test.h` 风格 harness 直接灌 CHI flit
   （仓库里 `SLLC/SLLC_UT` 是可参考的写法）。检查 `m_txHaDatCnt`、`rd/wrBankSuccCnt`。
2. **短仿真**：`csh run.csh 0 run [threads] [cycles]`，确认输出 `whole system exit at cycles : <N>`。
   注意 `run.csh` 会先 `rm -rf log` 再重建，建议在副本目录跑，避免覆盖已有日志。
3. **计数比对**：`log/L2Log/L2Buf_<chip>_<die>_<id>_state.txt`，逐项比对
   Rx/Tx HA/NOC DAT/SNP/RSP 计数、nocredit/buf full、bank dispatch fail/succ、`m_recvSnpOnce*`。
   注意文件在实例构造时就创建，实测 2500 周期内只写出了 `Current Time:1000` 一个窗口，即第一条统计至少需要
   一个 `log_interval_cycle`（1000 L2 周期）；
   短跑时把 `parameter_base/log_config.toml` 的 `log_interval_cycle` 调小再采样。
4. **回归**：`esl/TOP/top_Davinci/basic_regression_test.sh`。
5. **端到端**：在 `export_dv200_12top_2bot` 上跑 `case/mbtest_af01_*`（120 AIC block，rd:wr=1:1）作为带宽类基线，
   记录周期数与各 L2Buf 的 `*_state.txt` 汇总。

## 6. 实现风险、待确认问题与假设

### 风险

- **端口数不匹配**：`l2buf_per_port` 与 `direct_link_l2_cnt` 决定端口数（每实例 `l2buf_per_port + 4`）；
  改动实例数而不改 HHA 端口号会直接 assert（`SoC.cpp:1114-1120`）。
- **收发顺序**：`recv → send → sendCredit → tick` 的顺序会影响同周期插入；外部实现若并行化，需要按周期切片对齐。
- **RSP 子端口**：`sub_port_cnt_list` 里 RSP 是 2，但 bufferless L2 的用法未在本工程中体现（见 §3.1），是最容易出错的接口口径。
- **与 HHA 的压缩/元数据耦合**：`l2_compression_enable` 一旦打开，必须与 `hha.conf` 的压缩配置同步，
  否则数据长度与 `TMetaMem` 记录不一致。
- **日志覆盖**：`run.csh` 运行前删除 `log/`；不要在该目录直接跑对比实验。

### 待确认

- `TL2Buf`（非 bufferless）类在 DV200 中是否有使用场景；本文只看到 `TL2Bufless` 被实例化。
- RSP 2 个子端口在 direct-link bufferless 模式下的实际语义。
- bank 访问本身的固定周期（当前只能从 `bank_frequency_ratio=3`、`l2_pipe_depth=12` 推断）。
- `l2_fifolist_en=true` 时的扩展 txn 数：`m_mixQueueCapacityExt` 初值 256，读取 `mix_queue_capacity` 后被覆盖为
  `mix_queue_capacity + snp_fifo_capacity`（`TL2Config.cpp:101`、`:409`），即参考工程 64+64=128；`TL2TxnMgr` 用
  `m_capacity + 1 .. m_capacity_ext` 作为 fifolist 专用 entry（`TL2TxnMgr.cpp:50-58`），外部实现需确认这是否与硬件一致。
- `l2_dat_latency` / `tx_rsp_latency`（本工程为 0）在真实硬件上是否为 0。
- af01 在 2500 周期内没有产生 L2 收发计数，需确认哪个现有 case 能在小周期内触发 HHA→L2 的读写（或是否需要把
  `log_interval_cycle` 调小以便短跑采样）。

### 假设

- 外部实现保持 CHI 四通道语义与 credit 流控。
- 外部实现沿用参考工程 `export_dv200_12top_2bot` 的配置（512 bit、8 bank、2 group）。
- L2 不含 tag：所有命中/未命中判断都由 HHA 完成，L2 只是"地址 → bank"的存储。

## 7. 源码/配置索引

### 与 `01_buffer_hierarchy.md` 的差异（修正项）

`01` 把 L2Buffer 与 L3TAG/L4DAT 合写，以下与源码不一致，本文以其为准：

| 项 | `01` 的表述 | 源码事实 |
| --- | --- | --- |
| 模块名 | `TL2BufTop / TL2Bufless`（并提及 `TL2Buf`） | `SoC.cpp:844` 只实例化 `TL2BufTop`；实例是 `TL2Bufless`；`TL2Buf` 类存在但未实例化 |
| 端口数 | 未写明每实例端口数 | `s_chiPortCnt = l2BufNumPerPort + 4`，参考工程 `l2buf_per_port 0` → 每实例 4 口 |
| RSP 队列 | 未注明 `TL2Buf` 与 `TL2Bufless` 的 credit 差异 | `TL2Buf` 四通道统一 8 seat；`TL2Bufless` 的 SNP/DAT 为 `rx_async_latency + 3`（REQ/RSP 仍为 `s_chiCreditCnt=8`） |
| 队列深度 | 只列 `mix_queue_capacity=64` | `l2_fifolist_en=true` 时另有 `mix_queue_capacity_ext = mix + snp_fifo = 128` 个 fifolist 专用 txn |
| 读延迟 | 只列了 `l2_pipe_depth` | 读路径还经过 `TL2RdBuf`（`rd_buf_depth=4`）、pipe monitor 与 correlation buffer（10） |
| 配置来源 | `L2Buf.csv` | 还需 `TopologyAndIDMap.cfg` 的 `l2buf_per_port`、`interleave_log_size` 与 `daw.cfg` 的 `G_L2`（决定实例数与端口数） |

- `esl/MODEL/L2Buffer/include/TL2BufTop.h`、`TL2Buf.h`、`TL2Config.h`、`TL2Common.h`、`TL2TxnMgr.h`、`TL2TxBuf.h`、`TL2Fifo.h`
- `esl/MODEL/L2Buffer/src/TL2BufTop.cpp:21-125`
- `esl/MODEL/L2Buffer/src/TL2Buf.cpp`（构造 1329-1420、`work_phase` 1461-1496、`recvChiFlit` 1502、`sendChiFlit` 1559、
  `sendCredit` 1713、`rdDispatch` 1807、`wrDispatch` 1867、`schdSram` 1934、`peekAddrBank` 2472）
- `esl/MODEL/L2Buffer/src/TL2TxnMgr.cpp:24`
- `esl/MODEL/L2Buffer/src/TL2Config.cpp:27-70`、`:150-200`
- `esl/MODEL/SoC_MP_1982/src/SoC.cpp:844`（`TL2BufTop` 实例化）、`:1097-1120`（HHA ↔ L2Buf direct-link）
- `esl/MODEL/chi_interface/src/chi_common.cpp:558-570`（`l2BufNum` / `l2BufNumPerPort`）、`:1126-1130`（`l2buf_per_port`）
- `esl/TOP/top_Davinci/export_dv200_12top_2bot/parameter_AI_bottom/L2Buf.csv`
- `esl/TOP/top_Davinci/export_dv200_12top_2bot/parameter_AI_bottom/TopologyAndIDMap.cfg:40,79-82,107,176`
- `esl/TOP/top_Davinci/export_dv200_12top_2bot/parameter_AI_bottom/daw.cfg:7,40`
- 日志：`log/L2Log/L2Buf_*_state.txt`、`L2Buf_*TOP_state.txt`
