# MoonSim 实现待确认问题

对比现有实现（`memory-simulator`、`core-simulator`、`noc-simulator`）与 `docs/external_impl/` 后整理。按影响程度先列存在明确冲突或高影响假设的项，再按模块列参数、微架构与简化边界。

回复时可以按编号直接给结论，例如：

```text
一.1 = 8 bank（2 group × 4）
一.4 = 1.8 GHz
二.1 维持 TLM 算子级，不接 ChiWrapper
```

也可以直接提供缺失的原配置（`hbm3_9600M.ini`、`msd.cfg`、`davidV200_cloud_config.toml`、`coalesce_buffer.cfg` 等），用于对齐实现与默认值。

---

## 一、高优先级：明确冲突或对性能 / 架构影响较大

### 1. L2Buffer 物理 bank 总数：8 还是 16？（2× 差异）

- 文档 `07_l2buffer.md` §3.3 与 `08_interleaving.md` §3.7：`bank_cnt=8` 是**物理 bank 总数（`m_phyBankCnt`）**，`bank_group_cnt=2`，即共 8 个 64B bank、分 2 组（每组 4 个）。
- 现有代码 `memory-simulator/include/memsim/l2buffer/L2BufferConfig.h` 与 `l2b/BankMap.h` 把 `bank_cnt=8` 当成**每组 bank 数（`banksPerGroup=8`）**，总物理 bank 数算成 `2 × 8 = 16`。

**待确认：** 物理 bank 总数是 8（2×4）还是 16（2×8）？

### 2. L2Buffer `bank_frequency_ratio=3` 的语义与读延迟口径

- 文档自身有歧义：`01_buffer_hierarchy.md` §2.3 称 “bank 频率为核心 3 倍”，§3.1 又称 “按 `bank_frequency_ratio` 分频推进”；`07_l2buffer.md` §5.1 / §6 把 “bank 访问本身的固定周期” 标为待确认。
- 现有代码 `L2Buffer.cpp` 把 `bank_frequency_ratio=3` 解释为 **SRAM bank 每次访问占用 3 个 L2 周期**（1/3 速率），并叠加到读/写完成延迟上，读延迟变为 `3 + l2_pipe_depth(12) = 15` 周期。

**待确认：** `bank_frequency_ratio=3` 是 bank 速率为 L2 时钟的 1/3（每次访问 busy 3 周期），还是别的含义？bank 访问周期是已经含在 `l2_pipe_depth=12` 里，还是要额外叠加？

### 3. HBM 单通道峰值带宽与通道数口径

- `05_memory_subsystem.md` §5.1 按 `DMC_DATA_BUS_BITS(256) × DMC_RATE(9600 Mbps) / 8 = 307.2 GB/s` 算单通道峰值。
- 现有 `memory-simulator/data/dv200_hbm.cfg` 与 `HbmConfig` 认为文档把位宽和速率算了两次，实际按 **JEDEC 32 bit × BL8 = 32 B / tDFI(0.834 ns) = 38.4 GB/s** 建模（标准 HBM3 pseudo-channel）。每 HA 2 个 DMC = 76.8 GB/s，96 HA = 7.37 TB/s。
- `05_memory_subsystem.md` §6 里 `mbridge_channels=2` 与 `NUM_CHANS=1` 的对应关系也未写清。

**待确认：** 每个 HHA 下挂的 2 个 DMC，是不是 2 个 HBM3 pseudo-channel（各 38.4 GB/s）？

### 4. HHA 工作频率：1.8 GHz 还是 2.2 GHz？（文档内部矛盾）

- `02_ha_node.md` §2.3（`TopologyAndIDMap.cfg`）写 `hha 1.8 GHz`。
- `07_topology_node_tradeoff.md` §3 写 `HA / HHA (..., 2.2 GHz)`。
- 现有 `dv200_hha.cfg` 用 `1.8 GHz`。`HomeAgent` 的 TX 时钟取 `min(noc_freq, hha_freq)`。

**待确认：** HHA 目标频率以 1.8 GHz 为准吗？

### 5. 系统拓扑规模与 DAW IPoly 矩阵不匹配

现有 `noc-simulator/data/dv200/system.cfg` 是 **1 bottom die + 6 top die**（60 AIC、96 HA、48 条 3DIO，不含 die7–13 和 D2D 跨底 die 互联）。

`memory-simulator/data/dv200_daw.cfg` 的 `ipoly_bit_config_0..7` 来自双底 die 188 HA（`nWays=47`）的 `export_dv200_12top_2bot`，却套在了 96 HA（`nWays=3`、`localHaBits=5`、`memDieNum=1`）上。`08_interleaving.md` §3.4 写明 96/192 HA 与 92/94/184/188 HA 用的是不同矩阵（`bit_configs_1` vs `bit_configs_2`）。

另外 `dv200_daw.cfg` 假设单 MSD 窗口 `msd_size_msb=34`（16 GB，`addrLinearize = identity`）。一旦 `hhaNum=188`（`nWays=47`），`lowBits = 34 - 6 + 1 - 9 = 20`，小于矩阵最大输入位 23，配置加载会直接报错。真实 DV200 的 `msd_size_msb` 应 ≥ 38。

**待确认：**

1. 目标规模保持 **1 bottom + 6 top（60 核 / 96 HA）**，还是后续要扩到 **2 bottom + 12 top（120 核 / 188 HA + D2D SLLC）**？
2. 96 HA 场景下 `ipoly_bit_config` 是否继续用当前这 8 行？`msd.cfg` 里真实的 `sizeMsb` 和 `addrLinearize` 窗口定义是什么？

### 6. DAW 交织与 HHA / COC / 3DIO 路由断链

**HHA pipe 两套公式：**

- `DawModes.cpp` 算出 `daw.haPipId = symIdDMC = (p >> localHaBits) & 1`。
- `HomeAgent` 实际走 `intlv_->hhaPipe(addr, 2) = (pa >> 9) % 2`。两者不是同一个 bit。

**TOP → BOTTOM 选 3DIO / COC 没有走 DAW：**

- `DieEngine` 与 `Dio3d` 仍按 `(dst.port + 7 * dst.die) % n` 选链路 / 端口，而不是 DAW 的 `cobSuperPipeId` / `cobRingPortIdx` / `getV2003dIoId(addr)`。
- COC 聚合域因此变成 “走同一条 3DIO 链路的请求”，不是芯片上按地址划分的 20 核聚合域。
- `DawModes.cpp` 用 `partition = haId % 16; ioPortId = partition & 1` 近似查表。

**待确认：**

1. HHA 内部 `pipeId`（及对应 DMC 通道）以 DAW 的 `symIdDMC` 为准，还是以 `(pa >> 9) % 2` 为准？
2. TOP die 的 COC / 3DIO 路由是否要按地址接入 DAW，还是接受当前基于 `dst.port` 的静态网关交织？

### 7. COC 写合并规则偏保守

`memory-simulator/src/coc/coalesce/LockTable.cpp`：后到请求的 sector 必须**完全落在已有 entry 内**（`sb >= sectorBegin && se <= sectorEnd`）且请求尚未发出，才能合并。同一 256B cacheline 上相邻但不同 sector 的两个写（例如 0..63B 与 64..127B）会被判成 `Conflict`，停到前一条 retire，不会扩成一次更宽的写。

**待确认：** DV200 COC 对同 cacheline 内不同 sector 的写，是允许合并（扩展 sector mask / 合并写数据），还是只能做子集包含合并？

---

## 二、分模块待确认

### 1. AI Core（`core-simulator/` vs `06_aicore.md`）

| 类别 | 现有实现 | 待确认 |
| --- | --- | --- |
| 抽象层级 | `AiCore` 是 TLM 解析式 GEMM：输入 `M/N/K/tm/tn/tk`，没有 ISA、取指、译码、SIMT、Scalar、L1D、MVF DCache、STARS 寄存器、HSCB、WFE，也没有 `ChiWrapper` + SMMU + AA | 1. 继续 TLM 算子级（再加 Attention / Norm / AllReduce 等模板），还是要更细的核内微架构或 trace / 指令驱动？<br>2. 是否把 `ChiWrapper` / SMMU / AA 的固定延迟加进 BIU（`m_AA2RingLatency=5`、`m_Ring2AALatency=2`、`m_AA2DeviceLatency=4`、`SmmuDTlbLookupDelay=1`、`SmmuAwackDelay=1`）？ |
| 待标定参数 | `dv200_aicore.cfg` 里这些是模型假设：`l1_buffers=2`、`l0ab_buffers=2`、`l0c_buffers=2`（不校验 L1=512KB / UB=384KB / L0C=512KB）、`mte1_bytes_per_cycle=256`、`mte3_bytes_per_cycle=256`、`vec_elems_per_cycle=128`、`kick_latency=1` | 这些吞吐、槽位、启动延迟是否符合 DV200？tile 是否要受 L1 / L0 / UB 物理容量约束？ |
| 读写 flit 宽度 | `Bridge` 按 TOP die `flitBytes=64B` 对读写统一算 flit（512B 读/写都是 8 flit） | `06_aicore.md` §5.1：ESL 里**读每 64B 出 2 flit（512B = 16 flit），写按 512 bit 出 1 flit（512B = 8 flit）**。要不要还原这 2× 差异？ |
| BIU 与 cbusy | 默认 `cbusy_en=0`。`cbusy_update_win_num=64` 与 `cbusy_rd_ostd_waterline=512,384,256,128` 是猜测，只有 `step=128,88,88,164` 来自文档。双 CA 口为 `(addr / 512) & 1`。未建模 `partial_type=2`（跨 128B 小写扩成 128B）和 `L2cacheFeatureSize`（`NOT_ALLOC_*` / `PREFETCH_TGT`） | 1. `BIF_REV_LIMIT` 默认是否打开？真实 `cbusy_update_win_num` 和 4 档 waterline 是多少？<br>2. 双 CA 口路由、`partial_type=2`、`L2cacheFeatureSize` 要不要建模？ |
| 调度与并发 | `RoundRobinDispatcher` 按 block 轮询。核内 Cube 与 Vector epilogue 串行，不能跨 tile 重叠 | 要不要复刻 STARS 的 `SM_BATCH` / `group_dim` / `group_slice`，以及 Cube 与 Vector / MTE 的跨 tile 重叠？ |

### 2. COC / L1.5（`memory-simulator/src/coc/` vs `03_coc_coalesce_buffer.md`）

- **每 top die 实例数。** `03_coc_coalesce_buffer.md` §1 写 “16 个 COC，每个 2 ring port”。`manyring.csv`、`07_topology_node_tradeoff.md`、`08_interleaving.md` 和现有 `system.cfg` 都是 **8 个 COC / die（16 个 ring port `0x40..0x4f`）**。是否以 8 实例 / die 为准？
- **RX / TX buffer 延迟。** `03_coc_coalesce_buffer.md` §3.2 写 `p_rx_/p_tx_buffer_*_lat` 为 “REQ/RSP/SNP = 1 或 4，DAT = 1”。`dv200_coc.cfg` 全部设成 `1`。哪些通道实际是 4 周期？
- **`p_top_use_snp_channel_for_req=true`。** 参考工程打开，用 `a[10] ^ a[15] ^ a[20]` 把 REQ 分到 REQ 和 SNP 两个通道（REQ 带宽翻倍）。现有 `CocConfig` 禁止打开。要不要支持？
- **资源是整颗 COC 共享还是每条 pipeline lane 独立。** `p_schedule_buffer_size=32`、`p_lock_table_capacity=96`、`p_tx_req_buf_capacity=8`、`p_bypass_fifo_size=2` 目前都是整颗 COC 共享（4 条 lane 共用）。硬件口径是哪一种？
- **DAT 吞吐。** `03_coc_coalesce_buffer.md` §6 标为待确认。现有实现按 `p_bus_size_in_bit=512`（64B）× `p_dat_flit_throughput=2` = 128 B/cycle（单向）。是否正确？
- **未建模：**
  - 下行 DAT 限流 `p_coalesce_buffer_txdat_limit_*`（目前只有 `rd_txreq_limit`）；
  - 独立冲突缓冲 `m_pCnflBufMgr`（冲突请求继续占 `ScheduleBuffer` 槽）；
  - `p_schdbuf_full_policy=1`（反压 Ring）在现有 `Bridge` 上可能因共享 ready 队列堵住 RSP / DAT 而死锁（见 `noc-simulator/docs/DV200_IMPLEMENTATION.md` §6）；
  - `p_strict_order_en=true`（不可缓存读的 `CompAck`）、`p_rx_*_buffer_size=5` / `p_tx_rsp/dat_buffer_size=3/1` 的有限深度，以及 `cob_set_id_bit_config`（`p_tag_enable=false` 时未使用）。

### 3. 3DIO（`noc-simulator/src/dio3d/` + `LinkGateway` vs `04_3dio.md`）

- **位宽与转发。** `LinkGateway` 是 **store-and-forward**（整笔事务重组后再转发），链路 DAT flit 固定为 BOTTOM die 的 128B（2.5 GHz × 2 sub-ch × 128B = 640 GB/s / 链路 / 方向）。真实 3DIO 是 flit 级直通（cut-through）还是整包重组？物理位宽是 128B/flit 还是 64B/flit？
- **`p_max_credit2NOC=7` 与 `p_limit_enable=true`。** `Dio3dConfig` 把它理解成把 BOTTOM 侧 **RX buffer credit 窗口**从 12 截成 `min(12, 7) = 7`。限制的是 NoC → 3DIO 的接收窗口，还是 3DIO → NoC 的发送窗口？
- **`cbusy` 方向与编码。** `Dio3d` 对 RSP 取 `max(rxRsp, txReq, txDat)`，对 DAT 取 `max(rxDat, txReq)`，没有 `flit_cbusy_src`。这套组合是否与 RTL 一致？
- **非 xbar 细节。** 固定映射假设为 `t % srcPorts == s`（1 个 TOP port 对 2 个 BOTTOM port）。未实现 `04_3dio.md` §4.6 的 “非 xbar 下 REQ/SNP 可互换通道”，也没有 BOTTOM 侧 credit 的 RR 汇总。
- **跨频（2.5 GHz 3DIO vs 1.8 GHz Bottom NoC）。** 目前靠 `SimKernel` 离散时间戳，加上 `LinkGateway` 在 NoC `commit()` 里采样，没有额外异步 FIFO 同步延迟（`07_topology_node_tradeoff.md` §7 待确认）。

### 4. Home Agent / HHA（`memory-simulator/src/homeagent/` vs `02_ha_node.md`）

- **L2 容量，以及 `p_l2_cnt_per_hha=3` 与 `direct_link_l2_cnt=1` 的关系。**
  - 现有 `TagDir` 容量：`3 × 512 set × 10 way × 256B = 3.84 MB/HA`（96 HA 共 368.64 MB）。`h % 3` 选 L2，`(h / 3) % 512` 选 set，替换策略是 LRU。
  - **待确认：** 单 HHA 有效 L2 是不是 3.84 MB？`cacheline_size=256`（相对 CHI `flitSize=9` = 512B）对不对？`p_mata_to_l2_interleave_strategy=0`（Exclusive vs Inclusive）要不要影响 set / L2 索引？
- **模型自己加的参数**（`dv200_hha.cfg`）：
  - `tag_latency=2`。当前只对**读**计入 `tag_latency`；**写**直接发 `DBIDResp`，`writeDataIn` 只加 1 周期，不计 `tag_latency`。
  - `l2_alloc_on_read_miss=1`，所有写都是 **Write-Allocate + Write-Back**（不支持非分配写 / 直写）。
  - `p_protocol_que_depth=88`、`p_lock_table_capacity=192`、`p_merge_buffer_capacity=62` 全部按 **2 条 pipeline 共享**。需要确认是共享还是每 pipe 一份。
- **MergeBuffer。** 现有实现只做写并发配额计数，不做同 line 写合并（`LockTable` 会把同 cacheline 的后续请求先堵在队列里）。真实 HHA merge buffer 要不要支持同 line 写合并？
- **未建模：** 无一致性 snoop（`p_l2CacheDirWayCnt=10` 闲置）、无 CHI `RETRY/PCrdGrant`（只靠 `canAccept=false` 反压 NoC）、`p_req_mem_size=512` 未用、无压缩 / `TMetaMem`、无 DMC 命令超时提权（`02_ha_node.md` §6）。

### 5. L2Buffer（`memory-simulator/src/l2buffer/` vs `07_l2buffer.md`）

除第一节的 **bank 总数（8 vs 16）** 和 **`bank_frequency_ratio=3`** 之外：

- **Direct-link 4 端口并发。** `07_l2buffer.md` §3.2：每个 L2Buffer 有 4 个 direct-link CHI 端口对接 HHA（分属 2 个 bank group）。现有 `L2Buffer` 只有 **1 条串行收发口**（每周期 1 SNP、1 rx DAT flit、1 tx DAT flit = 64 B/cycle = 115.2 GB/s、1 WrRsp），高并发时会成为瓶颈。要不要按 2 group / 4 port 扩入口和出口带宽？
- **`l2_fifolist_en=true` 的扩展事务。** `07_l2buffer.md` §6 / §7：参考工程打开 `l2_fifolist_en`，另有 128 个 fifolist txn。现有 `L2BufferConfig` 禁止打开（只有 64 txn）。要不要补上？
- **Bank 哈希。** `BankMap` 把 `bank_intlv_correlate_pq_en` 绑到 `X ^ (X / phyBankCnt)`（`TL2Txn.cpp` 的 `bank_interleave_en`）。`08_interleaving.md` §3.7 另有 `peekAddrBank` 的 `X ^ X>>1 ^ X>>2 ^ X>>3` 再加 pq 基址。用哪一套？
- **周期内顺序与零延迟项。** 现有 `tick` 是先 `tx` 后 `rx`。`07_l2buffer.md` §4.3 要求 `recv → send → sendCredit → tick`。另外 `l2_dat_latency=0`、`tx_rsp_latency=0`、`rx_async_latency=0`（SNP/DAT 只有 3 个 credit），以及 RSP 双子端口（`sub_port_cnt_list=1,2,1,2`）的语义，文档 §6 都标为待确认。

### 6. HBM / DMC（`memory-simulator/src/hbm/` vs `05_memory_subsystem.md`）

除第一节的 **38.4 GB/s vs 307.2 GB/s** 之外：

- **文档没有、由模型假设的 HBM3 参数**（`dv200_hbm.cfg`）：
  - DRAM 时序（DFI 周期）：`tRAS=40`、`tRRD_S=2`、`tRRD_L=3`、`tWR=20`、`tRTP=4`、`tWTR_S=3`、`tWTR_L=7`、`tRTW=8`。
  - 刷新：`AREF_EN=1`、`PBR_EN=1`、`tREFI=4680`、`tRFC=420`、`tRFCpb=200`（没有 `SBR_*` same-bank refresh）。
  - 队列与 AXI：`row_bytes=1024`、`banks_per_bg=4`、`rd_queue_depth=128`、`wr_queue_depth=128`、`wr_drain_high=96`、`wr_drain_low=32`、`axi_bytes_per_cycle=32`、`ctrl_latency=4`。
  - **待确认：** 是否有 `HBM/hbm3_9600M.ini` 与 `<vendor>_<cap>gb_*.ini` 可以替换这些估算值？
- **3-SID 与地址映射。** `ZHUQUE_BA_MODE=48`（3 SID × 4 BG × 4 bank）在 `BankState` 里被展平成 12 个 BG，没有区分同 SID / 跨 SID 的 `tCCD` / `tRRD` / `tFAW`。`AddressMap` 用的是合成 XOR：`block ^ (block>>7) ^ (block>>13) ^ (block>>19) % 48`，不是 `HBM_121` 的真实映射。
- **TDM 分组。** `pi_tdm.ini` 有 CH1/CH2/CH3 唤醒阈值（63 / 95 / 127）。当前每个 HHA 只建 2 个通道的独立 `Tdm`，CH2/CH3 不会触发。真实芯片是 4 通道共用一组 TDM，还是 2 通道？
- **Posted write 与 QoS。** 写请求进入 `wrQ_` 后立即 +1 个 DMC 周期返回 AXI `B`。`TIMEOUT_PRI_RD/WR` 只取数组第 0 项 `256`（忽略多级 QoS 列表）。`EXEC_NUMBER=2` / `NUM_PFQS=1` / `QOS_POLICY=1` / `ECC_MERGE_ENABLE` 未建模。

### 7. NoC Ring 与性能对齐基线（`noc-simulator/` vs `07_topology_node_tradeoff.md` / `06_aicore.md`）

- **3 份手工补的 Ring 配置**（`noc-simulator/docs/DV200_IMPLEMENTATION.md` §3）：`port_sllc_d2d.toml`、`port_sllc_d2u.toml`（为通过校验，把文档里的 `l1SwapDirection=2` 改成了 `0`）、`Network_parameter_common.csv`（`etagReserveCycle=0`）。普通 NI 的 device-side credit 硬编码为 `2`（`Bridge::kOutCap`）。要不要和原始导出核对？
- **CHI-lite。** 当前没有 `CompAck`、`RETRY/PCrdGrant`、`Snp*` 一致性探听、QoS 字段。真实 LLM 算子（多核共享权重、AllReduce、原子累加）里，哪些需要补？
- **校准基线。** `06_aicore.md` 决策 #7 把基线定为 `mbtest_af01_*`。仓库里目前只有 `core-simulator/data/workloads/gemm_small.cfg`，文档也写明 ESL 参考日志是空载 / 短跑（计数为 0）。是否有 ESL 完整跑通 `af01` 或目标 LLM 算子的参考统计（周期数、带宽、L2 / HBM 命中率、3DIO / Ring 利用率）用来对齐？

---

## 回复用编号

| 编号 | 问题（短） |
| --- | --- |
| 一.1 | L2 物理 bank：8（2×4）还是 16（2×8） |
| 一.2 | `bank_frequency_ratio=3`：busy 3 周期，还是已含在 pipe 12 里 |
| 一.3 | 每 DMC 带宽：38.4 GB/s pseudo-channel，还是 307.2 GB/s |
| 一.4 | HHA 频率：1.8 GHz 还是 2.2 GHz |
| 一.5 | 拓扑规模（60/96 vs 120/188）以及 IPoly / `msd_size_msb` |
| 一.6 | HHA pipe 公式；COC / 3DIO 是否按 DAW 地址选路 |
| 一.7 | COC 同 line 不同 sector 的写能否合并扩展 |
| 二.1 | AI Core 抽象层级、包装延迟、核内参数、flit 口径、cbusy、调度 |
| 二.2 | COC 实例数、buffer 延迟、SNP 通道、资源共享、DAT 吞吐、未建模项 |
| 二.3 | 3DIO 位宽 / 转发、credit 方向、cbusy、非 xbar、跨频 |
| 二.4 | HHA L2 容量、tag 延迟、写分配、队列共享、merge、一致性 |
| 二.5 | L2 4 端口带宽、fifolist、bank 哈希、tick 顺序、零延迟 |
| 二.6 | HBM 时序来源、SID 约束、地址映射、TDM 分组、posted write / QoS |
| 二.7 | 手工 Ring 配置、CHI-lite 缺口、ESL 基线统计 |
