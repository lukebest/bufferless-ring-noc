# DV200 外部仿真器（12top_2bot）规范文档集

> 适用硬件：`esl/TOP/top_Davinci/export_dv200_12top_2bot`（chip_version 1982，单 chip，12 top die + 2 bottom die）。
> 文档语言：中文为唯一维护版本；旧英文镜像已归档，不再同步。
> 修订：2026-11-26 全量重写，替代 `archive/legacy_6top/` 下的 6top/1bot 版本。

## 1. 目标与范围

本目录定义一套**与 ESL 模型行为可对齐、但实现独立**的 DV200 系统仿真器规范，用于在 `esl/MODEL` 之外重建整芯片性能模型：

- 运行与 ESL 相同的负载（以 12top_2bot 的 af01 为基线），输出可比较的事务/flit 行为与端到端指标。
- 地址交织、端口编号、拓扑连接、频率与带宽口径必须与 12top_2bot 配置一致。
- 不要求复刻 ESL 的全部实现细节：按第 2 节的保真度契约实现即可。

**不在本目录范围**：ESL 模型代码修改、RTL、真实芯片流片配置的修正、6top/1bot 工程、英文翻译。

## 2. 保真度契约（本项目的核心约束）

| 模块 | 保真度 | 必须建模 | 明确不建模 |
| --- | --- | --- | --- |
| Ring / NoC | **周期精确** | flit 级注入/弹出、NI 缓冲、credit、RBRG、路由、L1/L2 swap、每域时钟 | — |
| COC | **周期精确** | 8 实例/die、coalesce/lock/conflict、pipe/set/channel、DAT 吞吐、反压 | tag 语义（`p_tag_enable=false`） |
| 3DIO + SLLC | **周期精确** | 96 链路、128 B flit、RX/pipe/TX、credit/cbusy、跨时钟 | 真实 TSV/PHY 电气细节 |
| AI Core | **算子/block 级** | block 调度、读写流量、地址序列、2 个 CA 口、CHI 注入 | ISA/opcode 执行、SPR、`.bin` 取指译码、核内流水线 |
| HHA | **功能级** | home 选择、tag/容量、写分配/写回、同 line 合并、固定延迟、背压、2 DMC/HA | 周期级 pipeline、snoop 目录、DRAM 命令调度 |
| L2Buffer | **功能级** | 8 bank（2×4）、3 周期 bank 忙、约 170 B/cycle 服务率、固定读延迟、写合并、背压 | 逐周期 SRAM/bank 仲裁 |
| HBM | **功能级** | 376 pseudo-channel、38.4 GB/s/通道、固定读延迟、写完成、可选 TDM | bank/row/refresh 时序、ECC、DFI 细节 |
| L3TAG / L4DAT / AICPU | **默认不在路径** | 仅在 `l3_cache_ca_en=true` 时按原样实例化 | 12top 默认配置不启用 |

> “功能级 + 固定延迟/带宽”指：事务计数、地址、顺序、容量和平均时延必须正确；允许用服务时间/队列近似替代逐周期微架构。精度门槛见 `10_verification.md`。

## 3. 12top_2bot 速查

| 项 | 值 |
| --- | --- |
| Die | 14 dies：die0/die7 = BOTTOM；die1-6、die8-13 = TOP；IO die14/15 未实例化 |
| AIC / AIV | 120 / 120（10 AIC/top die，每核 2 个 CA port；每 top die 20 个 port） |
| COC | 96（8/top die；每 die 16 ring port + 8 IO port） |
| HHA / L2Buf | 188 / 188（94/bottom die） |
| DMC / HBM pseudo-channel | 376 / 376 |
| 3DIO 链路 | 96（48/bottom，8/top die） |
| D2D SLLC | 28 条（配置列 die0→die7，按双向物理链路），32 port/bottom |
| Ring | bottom 28 ring（12 H + 16 V，840 CS）；top 2 ring × 21 CS |
| 时钟 | SoC 2.8；top NoC 2.5 / AIC 1.5 / HHA·L2B 2.2；bottom NoC·HHA·L2B·SLLC 1.8 / AIC 1.4；COC·3DIO 2.5；DMC 1.6 GHz |
| L2 容量 | 3.75 MiB/HA × 188 ≈ 705 MiB（739 MB） |
| HBM 带宽 | 38.4 GB/s × 376 ≈ 14.4 TB/s（理论峰值） |
| af01 基线 | 43120 cycles；HBM 读 108.4 MB / 写 2.36 MB；L2 命中 0.018% |

完整数值、地址窗口与配置来源见 `01_system_config.md`；它是全文档集的唯一数值基准。

## 4. 文档索引

| 文件 | 内容 |
| --- | --- |
| `01_system_config.md` | 12top_2bot 唯一硬件基线：die 图、计数、时钟、容量、地址窗口、生效配置文件、已知异常 |
| `02_simulator_architecture.md` | 仿真器总体架构：多时钟事件模型、模块图、CHI 端口/flit 契约、配置解析、简化规则、bring-up 顺序 |
| `03_ring_noc.md` | 周期精确 Ring/NoC：拓扑、CS/NI/RBRG、flit、credit、路由、L1/L2 swap、频比、计数器 |
| `04_coc.md` | 周期精确 COC：实例/端口、聚合与锁表、DAW pipe/set/channel、延迟与 DAT 带宽 |
| `05_3dio_sllc.md` | 周期精确 3DIO + D2D/D2U SLLC：链路映射、128 B flit、credit/cbusy、SLLC 数据通路 |
| `06_hha_l2buf.md` | 简化 HHA + L2Buffer：功能语义、L2 容量/tag、写合并、固定延迟/带宽、背压 |
| `07_aicore.md` | 算子/block 级 Core：无 ISA/opcode；af01 流量生成、CHI 注入契约、吞吐参数 |
| `08_hbm.md` | 简化 HBM：pseudo-channel、38.4 GB/s、固定延迟服务、TDM、地址映射 |
| `09_interleaving.md` | MSD/DAW/COC/HHA/L2Buf/DMC 全链路地址映射公式、12top 锚点与自检方法 |
| `10_verification.md` | af01 12top 验证：运行命令、基线指标、分模块验收门槛、日志口径、环境问题 |
| `11_decisions_and_open_items.md` | 设计决策、待确认项、相对旧文档的修正表 |
| `12_interleaving_hw_flow.md` | Interleaving 硬件执行流程：DAW/COC/HHA/L2Buf/HBMC/DMC 的实例数、分布、解码顺序与自检 |
| `13_ring_ni_flow_control.md` | Ring NI 流控：统计/汇聚/等级/消息传递/速率调节/令牌桶六步、12top 配置、启用与验收 |
| `archive/README.md` | 归档说明；旧 6top 文档与英文镜像仅作历史参考 |

## 5. 证据分级与写法约定

- **仓库事实**：可由本仓库代码/配置/日志直接核对，给出 `文件:行号`。
- **实测**：来自 `AF01_L2_REPORT.md` 或 12top `log/` 的实测数值，注明运行条件。
- **设计决策**：为实现选择的口径，记录在 `11`。
- **待确认**：仓库材料不足以确定，统一写“待确认”，不臆造。

所有模块文档的硬件数值必须引用 `01`；模块文档只补充该模块特有的接口、算法和验收项。

## 6. 生效配置来源（只读）

实现应直接解析 12top_2bot 工程下的配置，不复制 6top 数值：

- `soc_md.cfg`、`soc_mp.cfg`
- `parameter_AI_top/{TopologyAndIDMap.cfg,daw.cfg,coalesce_buffer.cfg,ring_cfg/manyring.csv,ring_cfg/port_*.toml}`
- `parameter_AI_bottom/{TopologyAndIDMap.cfg,daw.cfg,hha.conf,L2Buf.csv,ring_cfg/manyring.csv,ring_cfg/port_*.toml,nixbar_d2u_*.toml}`
- `parameter_base/{3Dio.cfg,msd.cfg,sllc_d2d_common.toml,public.ini,pi_tdm.ini,HBM/hbmsystem.ini,HBM/48BA_zhuque_hbm3_9600M.ini}`
- `case/mbtest_af01_nz_req256_stride512_tsize64512_rd903168_wr903168_loop1_atomic0/`

## 7. 缺失产物的处理

以下路径在本仓库中**不存在**，新文档不依赖它们：

- `docs/dv200_external_impl/tools/`（含 `dv200_intlv`、`trace_perf.py`）
- 仓库根 `noc_hook/`、`noc_trace/`
- `microbench_all/`、`DV200_NOC_TOPOLOGY.md`

因此 `09` 只给公式与用 ESL 现有日志对照的自检方法；`10` 把历史 trace 数值标为“不可复现参考”，验证以 `AF01_L2_REPORT.md` 与 12top `log/` 为准。

## 8. 构建与运行（12top_2bot）

```csh
cd esl/TOP/top_Davinci/export_dv200_12top_2bot
csh run.csh 0 make
csh run.csh 0 run [threads] [cycles]
```

直接运行 `./sim` 时需要库路径：

```bash
export LD_LIBRARY_PATH=$PWD/../lib:$LD_LIBRARY_PATH   # ../lib 由 run.csh 0 make 生成
./sim 200
```

正常退出会打印 `whole system exit at cycles : <N>`（`sim_main.cpp:50`）。af01 的完整运行与临时改动见 `10_verification.md`。

## 9. 归档

旧文档（6top/1bot 基准、英文镜像、open_questions/answers）已移到 `archive/legacy_6top/`。归档内容存在已修正的错误（例如把 die_type 方向读反、COC 实例数、HBM 307.2 GB/s、12top 仍按 96/188 HA 混用），**不得作为实现依据**。
