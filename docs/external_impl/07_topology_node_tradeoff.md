# 07 DV200 拓扑外部复刻：LLM 算子级负载下的节点取舍

> English version: `en/07_topology_node_tradeoff.en.md`

## 1. 文档定位与证据分级

本文回答一个问题：**在外面复刻 DV200 拓扑、用来跑真实 LLM 算子级工作负载时，哪些节点模块是必要的，哪些可以暂不需要或高度抽象。**

- 范围：`esl/TOP/top_Davinci/export_dv200_12top_2bot`（chip_version 1982）+ `esl/MODEL/Ring` + `esl/MODEL/SoC_MP_1982`；拓扑细节以 `DV200_NOC_TOPOLOGY.md` 为准。
- 负载定义：真实 kernel（`.bin` + SQE）按算子/layer 下发，注入形态见 `DV200_WORKLOAD_INJECTION_LLM_zh.md`。
- 证据分级与索引口径同 `README.md` 的「阅读约定」；模块职责、接口、性能对齐细节分散在 `01`–`06`，本文只给取舍结论。
- 本文的「必需 / 按需 / 可省」是**外部实现建议**（推断），每一条都给出其依据的仓库事实。

## 2. 复刻所需的节点规模

| 层级 | 规模（`export_dv200_12top_2bot`） | 证据 |
| --- | --- | --- |
| Bottom die 的 Ring | 28 个 Ring：H0–11 + V12–27，840 CS | `DV200_NOC_TOPOLOGY.md` §0 |
| Bottom die 的 NI / 设备 | 434 个 NI；HA 96、3DIO 96、D2D_SLLC 32、D2U_SLLC 16、STARS 1 | `parameter_AI_bottom/ring_cfg/manyring.csv` |
| 跨环 RBRG 端点 | 192 个连接点 × 6 个 NI | 同上 |
| Top die 的 Ring | 每颗 die 2 个 Ring × 21 CS，18 个 NI（AIC 10 + COC 8） | `parameter_AI_top/ring_cfg/manyring.csv` |
| Top die 的 AIC | 10 个，双 CA 口；指令下发走 CHI 写（基址由 `daw.cfg` 的 `InstSpace` 给出） | `TopologyAndIDMap.cfg` 的 `ai_core_port_list`、`port_cnt_per_aic` |
| 3DIO 链路 | 48 条（bottom → 6 颗 top die，每颗 8 条） | `daw.cfg` 的 `3dio_port_by_sllcId` |

实际参与访问和搬运数据的路径（`SoC_MP_1982/src/SoC.cpp` 中 AIC 的 CHI 端口、HA、3DIO、SLLC、COC 都通过 `ManyRing::connectDevice` 接入）：

```text
AIC(CA×2) -> AIC_NI -> top Ring -> COC -> COC_NI -> Ring -> 3DIO -> 3DIO_NI -> bottom Ring -> HA_NI -> HHA -> L2Buf(HHA 直接写)
                                                                                                  -> DDRInt -> HBM
COC -> 3DIO -> SLLC_D2D -> 对端 die(SLLC xbar) -> 3DIO -> ...
```

## 3. 必须还原的节点

缺少以下节点，或把节点过度简化，都会改变 LLM 的访存行为，或者得到与真实芯片不一致的性能结论。

| 节点 | 为什么必需 | 依据 |
| --- | --- | --- |
| AIC 核 + CHI CA 口 + 1.5GHz / NoC 频率比 | 决定算力、发射节奏和访存并发；必须真正运行 kernel（`.bin` + SQE），不能用 trace 替代 | `DV200_WORKLOAD_INJECTION_LLM_zh.md`；`TopologyAndIDMap.cfg` |
| AIC_NI | 每核 2 口、0x101 写回与读数据、0x102/0x100 探听路径，直接影响 AIC 侧的带宽 | `SoC.cpp` 的 AIC `connectDevice` |
| Top Ring | 2 环 × 21 CS，子通道 REQ1/RSP2/SNP1/DAT2，2.5GHz；拓扑、环数和子通道数共同决定 AIC → COC 的争用 | `parameter_AI_top/ring_cfg/manyring.csv` |
| COC（`TOP_DIE/COALESCE_BUFFER`） | 每颗 die 8 个实例，负责合并写和读；去掉后会改变写放大以及 3DIO 链路对端的带宽占用 | `03_coc_coalesce_buffer.md` |
| 3DIO（`T3Dio`，2.5GHz） | 48 条链路，需要建模压缩、聚合、跨频和往返时延；跨 die 的带宽和时延由它决定 | `04_3dio.md`、`parameter_base/3Dio.cfg` |
| HA / HHA（`hha_top` + `hha_core`，`MATA`，2.2GHz） | 96 个端口，负责 home 映射、探听和有序性；LLM 多核共享权重 / KV 的一致性都靠它 | `02_ha_node.md`、`parameter_AI_bottom/hha.conf` |
| L2Buffer / L3TAG / L4DAT（`direct_link_hha_l2=true`，`l2_bufferless_en=true`） | 决定 KV cache 和权重能否复用、实际 HBM 带宽 | `01_buffer_hierarchy.md` |
| 内存时序 | 按目标模型保留 `HBM_121`（含 DMC 通道、bank 时序）或 `BAILU`；纯功能级内存无法用于给 LLM 带宽下结论 | `05_memory_subsystem.md`、`run.csh`（`USE_HBM_V121=1`） |
| 多算子叠加 | 需要由小到大逐步扩大规模（matmul、attention、norm、AllReduce/barrier 同步），以验证算子级时延和同步行为 | 本文建议 |

## 4. 按需保留的节点

以下节点在多数算子负载下可以先用简化模型代替，待跨 die 分布或带宽成为瓶颈时再按原样还原。

| 节点 | 何时必须 | 简化方式 |
| --- | --- | --- |
| D2D_SLLC（32 个实例）+ xbar | 跑多 die 并行（张量并行、权重或 KV 分片）时 | 单 die 能放下时，可先用「每 die 一条 SLLC 链路」 |
| COC 的 L1.5 精确细节 | 写合并导致的带宽偏差成为主要误差来源时 | 先用等带宽的 FIFO 或合并器近似，保留端口级的带宽和时延 |
| SMMU / DAW 地址映射 | 同时调整 PA 布局或改变 HHA 分区时 | 可先简化为一层地址翻译，但 `InstSpace`、`hha_intlv_mode`、`hha_intlv_mod_bits`、`direct_link_l2_cnt` 必须保留 |
| 非主要节点 `LPDDR_1982`、`HBM3E`、`UB`、`PCIE`、`SDMAM/AXI_STREAM_BUS`、`MUX_3DIO` | 负载用到 SDMA 拷贝或 IO 通路时 | 保留端口但空跑 |
| 功耗模型与 NoC trace 钩子 | 建立上限或做瓶颈分析时 | 用日志计数器代替（见 `README.md` 的日志表） |

## 5. 可以省略或高度抽象的节点

- **D2U_SLLC / IODIE**：IO die14 在本导出中未实例化；LLM kernel 不访问 IO 时可以完全省略。
- **die7–die13**：是 die0–die6 的复制，拓扑研究直接取 7 颗即可（当前文档已这样处理）。
- **STARS 中除 task 下发以外的功能**：只保留最小 doorbell / SQE 注入路径，不必复刻完整软件栈。
- **AICPU（Linx 920/850）、DVPP、JPEG / VPC / ISP 等媒体通路**：与 LLM 无关，删除。
- **L3_DAT、L2Buffer_3DSRAM、Davinci_L2Buf**：不在主路径（`01_buffer_hierarchy.md` §6）。
- **Guardian_3D、HSCB、POWER_MONITOR / VASA 统计**：只用于后置分析，可以删除或做空桩。
- **RBRG 的 i-tag / e-tag / SWAP 细节**：作为第二轮对齐项。先用简单的固定优先级仲裁近似环间桥接；等拓扑带宽结论稳定后，再还原 i-tag 和 L2 swap，因为精确还原会影响环间流控和延迟。
- **TaskScheduler / TgModel 流量生成器**：只在没有真实 kernel、改用 micro-benchmark 时作为替代；已有 kernel 时不需要。

## 6. 最小闭环实施顺序

1. 1 颗 top die（AIC + NI + Top Ring + COC）+ 1 颗 bottom die（3DIO + HA + L2Buf + 内存），先跑单核 matmul 和 attention。
2. 扩到 6 颗 top die 的 Ring / COC / 3DIO 静态拓扑，验证跨 die 带宽和 HHA 分区。
3. 补齐 bottom 28 Ring 的 RBRG、D2D 和多路访问交织，并按 flit trace 对比注入 / 弹出 / RBRG 计数。

## 7. 风险与待确认

- 本导出只配置了 `0->7` 方向、共 28 条 `d2d_sllc` 链路，没有反向行；外部实现时应按「同一物理链路双向」处理（`DV200_NOC_TOPOLOGY.md` §14 第 21 项）。
- `case/top.toml` 当前指向 d03，但 trace 显示实际运行的是 af01；外部复刻前需确认 case 选择是否生效（`NOC_TRACE_TOPOLOGY_LINK_MODEL_zh.md` §1.2）。
- 3DIO 与 bottom NoC 存在跨频（2.5GHz vs 1.8GHz），跨频实现方式仍未确认（`DV200_NOC_TOPOLOGY.md` §14 第 20 项）。

## 8. 源码 / 配置索引

- `DV200_NOC_TOPOLOGY.md`、`DV200_NOC_TOPOLOGY.svg`
- `DV200_WORKLOAD_INJECTION_LLM_zh.md`、`DV200_WORKLOAD_INJECTION_LLM_en.md`
- `esl/MODEL/SoC_MP_1982/src/SoC.cpp`（`new_ai_top_die`、`connectDevice` 调用）
- `esl/TOP/top_Davinci/export_dv200_12top_2bot/parameter_AI_bottom/ring_cfg/manyring.csv`
- `esl/TOP/top_Davinci/export_dv200_12top_2bot/parameter_AI_top/ring_cfg/manyring.csv`
- `esl/TOP/top_Davinci/export_dv200_12top_2bot/parameter_AI_*/TopologyAndIDMap.cfg`
- `esl/TOP/top_Davinci/export_dv200_12top_2bot/parameter_AI_bottom/daw.cfg`、`parameter_AI_top/daw.cfg`
