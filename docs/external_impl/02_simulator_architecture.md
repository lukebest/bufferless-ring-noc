# 02 仿真器总体架构

> 本文定义外部仿真器的骨架、时间模型、模块边界与 CHI 契约。模块细节见 `03`–`08`。
> 目标硬件基线见 `01_system_config.md`。

## 1. 设计目标与非目标

**目标**

1. 在同一份 12top_2bot 配置与同一份 af01 负载下，产出与 ESL 可比较的端到端指标：事务数、路由分布、带宽、平均/分位延迟、完成周期。
2. Ring/NoC、COC、3DIO/SLLC 达到 flit/credit 级时序；其余模块达到功能级 + 固定延迟/带宽。
3. 所有地址→ID 映射与 ESL 逐位一致（`09`）。
4. 配置驱动：拓扑、端口、频率、容量全部来自 `export_dv200_12top_2bot`，不硬编码。

**非目标**

- 不复刻 AI Core 的 ISA/opcode、SPR、核内流水线、`.bin` 执行。
- 不复刻 HBM 的 bank/row/refresh 时序、ECC、DFI 细节。
- 不复刻 L2Buf 的逐周期 SRAM bank 调度、HHA 的逐周期 protocol pipeline。
- 不复刻 L3TAG/L4DAT、AICPU、IO die、DVPP/ISP/UB/PCIe（默认配置不启用或不在主路径）。

## 2. 保真度与误差预算

| 模块 | 时间语义 | 关键误差来源 | 可接受误差（相对 ESL） |
| --- | --- | --- | --- |
| Ring / NoC | 每域周期推进，flit 级 | 仲裁/swap 细节 | 路由 100%；flit 数 ≤1%；p50 延迟 ≤5% |
| COC | 每 2.5 GHz 周期推进，flit/事务级 | 聚合窗口、doze | 请求数 ≤2%；DAT 字节 ≤2% |
| 3DIO/SLLC | 每 2.5/1.8 GHz 周期推进，128 B flit | store-forward、跨时钟 | 链路 flit 数 ≤2%；延迟 p95 ≤10% |
| AI Core | 事件/服务时间 | 无 ISA，只有 block 级流量 | 总读写字节 ≤1%；block 完成顺序一致 |
| HHA/L2Buf | 事件 + 固定延迟/带宽 | 无 bank 冲突/pipeline | 命中率 ±0.05 个百分点；平均延迟 ±15% |
| HBM | 事件 + 每通道带宽/固定延迟 | 无 DRAM 时序 | 平均带宽 ±10%；总读字节 ≤1% |

误差门槛的验收方法见 `10_verification.md`。

## 3. 时间模型

### 3.1 全局时间与时钟域

- 全局时间单位：**ps（整数）**，避免浮点累计误差。
- 每个域一个 `period_ps`：SoC 2.8 GHz、top NoC 2.5 GHz、bottom NoC 1.8 GHz、COC/3DIO 2.5 GHz、AIC 1.5/1.4 GHz、HHA/L2B 2.2/1.8 GHz、SLLC 1.8 GHz、DMC 1.6 GHz（`01` §4）。
- 实现建议：离散事件队列 + 每域“下一个 tick”事件。周期精确模块只在自身域 tick 被唤醒；简化模块用延迟事件（`schedule(now + latency)`）。
- ESL 的 `work_phase()`/`xfer_phase()` 两阶段语义等价于“本周期计算 → 周期末提交”。外部实现必须保证同一周期内**先收后发**，credit 在本周期发送、下一周期可见。

### 3.2 模块内推进顺序

周期精确模块统一采用：

```
recv()        # 从上游端口取走本周期可见 flit
send()        # 向下游端口写 flit（受 credit 限制）
send_credit() # 返还本周期消费的 credit
tick()        # 更新 buffer/pipe/仲裁状态
```

这与 `TL2Buf.cpp:1461-1496`、`hha_core.cpp:952-1114`、`3Dio.cpp:174-196` 的顺序一致。简化模块可只实现 `recv → service → delayed send`。

### 3.3 跨时钟域

- 频率不同的链路按“源域发送时刻 + 链路延迟（以目标域周期计）”建模；除非配置另有说明，不额外增加异步 FIFO 延迟（与 ESL 12top 行为一致）。
- 3DIO 2.5 GHz ↔ bottom NoC 1.8 GHz 的频比必须在链路层体现；SLLC PHY 与 bottom ring 同为 1.8 GHz（D2D），按同频链路处理。

## 4. 模块图与端口

```
TOP die (×12)                                          BOTTOM die (×2)
┌─────────────────────────────────────────┐            ┌──────────────────────────────────────────┐
│ AIC0..9 (各 2 CA port)                  │            │ 28 Ring (12 H + 16 V)                    │
│        │ 0x00..0x13                    │            │   ├─ 96 HA ring port → 94 HHA            │
│   Top Ring ×2 (21 CS)                   │            │   │        └─ L2Buf ×94 (direct-link)   │
│        │ 0x40..0x4f                    │            │   │        └─ DMC ×188 → HBM           │
│   COC ×8 (每个 2 ring port + 1 IO port)  │            │   ├─ 96 3DIO ring port (48 链路)         │
│        │ 0x50..0x57                    │            │   ├─ 32 D2D_SLLC port (28 链路)          │
└────────┼────────────────────────────────┘            │   ├─ 16 D2U_SLLC port (0 有效)           │
         │ 3DIO 链路 8 条/top die                       │   └─ STARS 0x280                         │
         └─────────────── 96 条（48/bottom）───────────►│                                          │
                                                        │ die0 ↔ die7：28 条 D2D SLLC              │
                                                        └──────────────────────────────────────────┘
```

- 端口 ID、数量、方向见 `01` §3；3DIO/SLLC 精确映射见 `05`。
- Top die 的 AIC 与 COC 同挂 2 条 ring；COC 的 IO port 对接 3DIO。
- Bottom die 的 HA 端口经 ring NI 接入；HHA 与 L2Buf 之间是 4 条 direct-link CHI（bufferless：port1/2 读，port3/4 写/SNP/DAT；`SoC.cpp:1116-1122`）。
- 跨 bottom 流量（die0 ↔ die7）只走 28 条 D2D SLLC；top die 只连本 half 的 bottom（die1-6→die0，die8-13→die7）。

## 5. CHI-lite 契约

### 5.1 通道与 flit

| 项 | 取值 | 依据 |
| --- | --- | --- |
| 通道 | REQ / RSP / SNP / DAT（+ 控制 TXCTL/RXCTL） | `chi_common.h:634-648` |
| 子通道 | REQ 1、RSP 2、SNP 1、DAT 2 | `manyring.csv:1`；`3Dio.cfg:44`；`L2Buf.csv:14` |
| flit 宽度 | 512 bit = 64 B | `hha.conf:112-114` `p_chi_data_width_noc_*=512`；`ChiBuf.csv:2` `bus_size 512` |
| 最大请求 | 256 B（L2Buf）；AIC 侧按 64 B flit 拆分 | `L2Buf.csv:13`；`ai_flit_min_size` |
| 流控 | 每通道/子通道 credit | `CHIPort` / `ChiLink` |
| 一致性 | **不实现 snoop 目录**；无 `Snp*` 数据面（12top 默认 `p_device_attr_en=false`） | `hha.conf:396` |

### 5.2 字段

REQ 至少携带：`srcid`、`tgtid`、`txnid`、`opcode`、`size`、`addr`、`qos`、`ns`、`order`、`memattr`、`snoopme`、`excl`、`cacheable`。
RSP 携带：`srcid`、`tgtid`、`txnid`、`opcode`、`resp`、`dbid`。
DAT 携带：`srcid`、`tgtid`、`txnid`、`opcode`、`resp`、`dataid`、`be`、`data[512b]`。
字段布局以 `CHIReqInfo / CHIRspInfo / CHISnpInfo / CHIDatInfo` 为准（`chi_common.h:1822/2688/2928/3227`），外部实现可裁剪未用字段，但上述字段必须保留。

### 5.3 opcode 子集

默认 12top 数据面只需要：

| 类别 | opcode |
| --- | --- |
| 读 | `ReadShared`、`ReadUnique`、`ReadClean`、`ReadOnce`、`ReadNoSnp`、`ReadNoSnpSep` |
| 写 | `WriteUnique`、`WriteNoSnp`、`WriteNoSnpPtl`、`WriteBack`、`WriteClean` |
| 响应 | `Comp`、`CompDBIDResp`、`DBIDResp`、`CompAck` |
| 数据 | `CompData`、`DataSepResp`、`CopyBackWrData`、`NonCopyBackWrData` |
| 原子（可选） | `AtomicAdd/Sub/And/Or/Xor/Swap`（af01 `atomic=0`，第一版可不实现） |

- `CompAck` 只用于不可缓存读的严格序（`coalesce_buffer.cfg:85 p_strict_order_en=true`），由 COC 在数据后生成；AIC 不发送（`04` §4.4、`07` §4）。
- 不实现 `RETRY/PCrdGrant`：HHA/COC 满时用 credit/`canAccept=false` 反压。
- 不实现 QoS 调度，但保留 `qos` 字段透传。

### 5.4 事务关联与顺序

- REQ 用 `(srcid, txnid)` 唯一标识；RSP/DAT 必须原样带回。
- 同一 master 的写请求同地址保序；不同地址可乱序。
- 读数据允许乱序返回，由 `txnid` 关联。
- `dbid` 由 HHA 分配，用于写数据/完成配对。
- 端到端事务完成 = 收到对应 `Comp/CompDBIDResp` 与全部数据。

## 6. 配置解析

启动时只解析一次，构建只读 `SystemConfig`：

1. `soc_md.cfg` → die 数/类型、main clk。
2. 每 die `TopologyAndIDMap.cfg` → 频率、CA port 列表、`port_cnt_per_aic`、`direct_link_*`、`ai_flit_min_size`。
3. `ring_cfg/manyring.csv` + `Network_parameter*.csv` + `port_*.toml` → ring/NI/RBRG 拓扑与缓冲。
4. `daw.cfg` + `msd.cfg` → 地址映射（`09`）。
5. `coalesce_buffer.cfg`、`3Dio.cfg`、`hha.conf`、`L2Buf.csv`、HBM ini → 模块参数。
6. 生成派生表：`haId→portId`、`portId→partitionId`、`partition→3DIO/COC`、`V ring detour`、`D2D/D2U` 连接表。

解析失败（端口数不整除、地址窗口不覆盖、频率缺失）必须启动即报错，不允许静默取默认值。

## 7. 地址解码服务

所有模块共享同一个只读 `AddressMap`（`09`）：

```
decode(pa) -> {
  ha_id, ha_pipe_id, home_mem_die,
  partition_id, coc_id, coc_ring_port, coc_local_pipe, coc_local_set, coc_channel,
  io_port_id, l2_instance, l2_banks, dmc_channel, dram_bank (optional)
}
```

- TOP 侧模块用 `decode` 选 COC/3DIO；BOTTOM 侧用 `decode` 选 HHA/L2/DMC。
- 同一个 `pa` 在所有模块中必须得到相同结果；不允许模块各自实现位运算。
- 自检锚点与分布方法见 `09` §7。

## 8. 实现分层建议

```
config/      # 解析 12top cfg/csv/toml/ini，生成只读参数与连接表
addr/        # MSD/DAW/COC/HHA/L2Buf/DMC 纯函数
chi/         # flit 结构、端口、credit、链路延迟
clock/       # 多域事件调度器
modules/
  ring/      # 周期精确
  coc/       # 周期精确
  dio3d/     # 周期精确
  sllc/      # 周期精确（D2D；D2U 空桩）
  aic/       # block/算子级流量源
  hha/       # 功能级
  l2buf/     # 功能级
  hbm/       # 功能级
stats/       # 计数器、直方图、trace
top/         # 12top_2bot 组装与 bring-up
```

- 周期精确模块实现 `tick(domain_cycle)`；简化模块实现 `receive(transaction)` 与延迟回调。
- 所有模块暴露统一计数器接口：`rx/tx_flits[ch]`、`bytes[ch]`、`stall_cycles`、`queue_occupancy`、`latency_histogram`。

## 9. 可观测性

最小计数器集（与 `10` 的日志口径对应）：

| 模块 | 计数器 |
| --- | --- |
| Ring/NI | 注入/弹出 flit、每通道/子通道字节、credit stall、swap 次数、RBRG 转发 |
| COC | rx/tx 每通道、coalesce/bypass 数、lock/conflict、DAT 字节、doze |
| 3DIO | 每链路/端口 rx/tx flit、pipe 占用、credit stall、cbusy 级别 |
| SLLC | 每链路/通道 flit、PLD 占用、低功耗状态 |
| HHA | 请求数、L2 hit/miss、DDR 读/写字节、merge 数、队列满 |
| L2Buf | bank 访问数、读写字节、pipe 占用、credit stall |
| HBM | 每通道读/写字节、平均延迟、队列深度 |
| AIC | block 开始/结束、读写字节、每 port 事务数 |

trace 采用 CSV：`time_ps,module,event,ch,sub,src,dst,txnid,addr,size,opcode,latency`。是否全量落盘由运行参数控制。

## 10. Bring-up 顺序

1. **地址层**：实现 `09` 的纯函数，用 af01 地址锚点自检（不依赖任何缺失工具）。
2. **单 top + 单 bottom 最小闭环**：1 个 AIC → top ring → 1 个 COC → 1 条 3DIO → bottom ring → 1 个 HHA/L2Buf → HBM。验证 flit 走通、credit 不泄漏。
3. **单 half**：6 top + 1 bottom，跑 af01 的子集（降低 `block_dim`），验证 3DIO/COC/HHA 端口映射。
4. **全芯片 12top_2bot**：打开 120 AIC、96 COC、96 3DIO、28 D2D，跑完整 af01。
5. **性能对齐**：按 `10` 的指标逐项收敛。

每一步都以“干净退出 + 计数器守恒”为门槛：注入 flit = 弹出 flit + 在途 flit；credit 归还数 = 消费数。

## 11. 与 ESL 的对应关系

| ESL 概念 | 外部实现 |
| --- | --- |
| `ChiModule` + `work_phase/xfer_phase` | 模块 `tick`/事件回调 |
| `CHIPort` + `opposite_port` | 端口对象 + credit 队列 |
| `TMultiRing::connectDevice` | 配置生成的 NI 连接表 |
| `TUniSchd` 多线程 | 单线程事件队列（第一版）；可选多线程按 die 分片 |
| `TDaw/TMsd` | `AddressMap` 纯函数 |
| `MemoryModule` PV | 可选后门，仅用于功能校验 |

## 12. 源码索引

- `esl/MODEL/chi_interface/include/{chi_common.h,ChiModule.h,CHIPort.h,ChiLink.h}`；`esl/doc/MODEL/chi_interface.md`
- `esl/MODEL/Ring/doc/ring_model_spec.md` §12（work/xfer 时序）
- `esl/MODEL/SoC_MP_1982/src/{SoC.cpp,SoC_MD.cpp,SoC_MP.cpp}`；`EslTop_1982/src/EslTop.cpp`
- `esl/MODEL/Utility/{TDaw.cpp,TMsd.cpp}`
- 12top 配置文件见 `01` §7
