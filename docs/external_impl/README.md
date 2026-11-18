# DV200 外部实现方案文档集

本目录面向“用外部实现（自研 RTL / 第三方 IP / 行为模型）替换或对接 DV200 ESL 模型中对应模块”的场景，
按模块给出职责边界、对外接口、内部结构、性能对齐方法与风险清单。

## 文档索引

| 文件 | 覆盖对象 | 主要源码/配置依据 |
| --- | --- | --- |
| `01_buffer_hierarchy.md` | 各层级 buffer 节点概览：L1.5→L2→L3 节点链（L2Buffer、L3TAG、L4DAT）与 SLLC；L2Buffer 的实现细节见 07，COC 见 03，HHA 见 02，核内 L1 不在范围 | `esl/MODEL/L2Buffer`、`L3TAG`、`L4DAT`、`SLLC`、`CoreL3Wrapper`；英文版 `en/01_buffer_hierarchy.en.md` |
| `02_ha_node.md` | HA / HHA 节点（`hha_top` + `hha_core`） | `esl/MODEL/MATA`、`parameter_AI_bottom/hha.conf`；英文版 `en/02_ha_node.en.md` |
| `03_coc_coalesce_buffer.md` | COC 模块（`TCoalesceBuf`，L1.5 聚合 buffer） | `esl/MODEL/TOP_DIE/COALESCE_BUFFER`、`parameter_AI_top/coalesce_buffer.cfg`；英文版 `en/03_coc_coalesce_buffer.en.md` |
| `04_3dio.md` | 3DIO 模块（`T3Dio`，跨 die 链路控制器） | `esl/MODEL/3DIO`、`parameter_base/3Dio.cfg`、`SoC_MD.cpp`；英文版 `en/04_3dio.en.md` |
| `05_memory_subsystem.md` | Memory 子系统：功能型 `MemoryModule` + `HBM_121` 时序模型 | `esl/MODEL/Memory`、`esl/MODEL/HBM_121`、`parameter_base/HBM/*.ini`；英文版 `en/05_memory_subsystem.en.md` |
| `06_aicore.md` | AI Core（Davinci 核）：`TEslIntfBase` 语义接口、CHI 端口、核内 Cube/Vector/SIMT/MTE/BIU | `esl/MODEL/Davinci`、`davinci_model_v350_supercube`、`aic_chi_wrap.csv`、`davidV200_cloud_config.toml`；英文版 `en/06_aicore.en.md` |
| `07_topology_node_tradeoff.md` | 外部复刻 DV200 拓扑、跑真实 LLM 算子级负载时的节点取舍：必需 / 按需保留 / 可省略或高度抽象，以及最小闭环实施顺序 | `DV200_NOC_TOPOLOGY.md`、`SoC_MP_1982/src/SoC.cpp`、`parameter_AI_*/ring_cfg/manyring.csv`、`parameter_AI_*/daw.cfg`；英文版 `en/07_topology_node_tradeoff.en.md` |
| `07_l2buffer.md` / `07_l2buffer_en.md` | L2Buffer（`TL2BufTop` / `TL2Bufless` / `TL2TxnMgr`）外部实现：direct-link 端口绑定、bank 调度、credit、读延迟链路、计数器口径与验证方法（中英各一份，章节对应） | `esl/MODEL/L2Buffer`、`SoC_MP_1982/src/SoC.cpp:844,1097-1120`、`parameter_AI_bottom/L2Buf.csv`、`parameter_AI_bottom/TopologyAndIDMap.cfg` |

## 阅读约定

- **仓库事实**：直接来自代码、配置或日志的内容，标注源码路径（`file:line` 形式）。
- **外部实现建议**：为替换实现给出的工程建议，属于推断，不表示仓库已有实现。
- **待确认**：现有代码/配置不足以确定的项，明确列出，不做臆造。
- 配置数值均取自 `esl/TOP/top_Davinci/export_dv200_12top_2bot/` 下的参考工程；不同导出工程可能不同。

## 统一文档模板

> `07_l2buffer.md` 沿用本模板，§7「源码/配置索引」下的 `### 与 01 的差异（修正项）` 小节给出与 `01` 的差异修正。
> 它附有英文版 `07_l2buffer_en.md`，章节编号与中文版一一对应；英文版命名沿用 `DV200_*_en.md` 的 `*_en.md` 惯例。
> `en/` 子目录存放 `01`–`07_topology_node_tradeoff` 的完整英文版（`<name>.en.md`），每份文件顶部均给出中英互链；
> `07_l2buffer` 的英文版按既有命名放在本目录 `07_l2buffer_en.md`。

每份文档包含：

1. 文档定位与证据分级
2. 模块职责、实现边界、外部实现方式与集成依赖
3. 对外接口：输入输出、参数、时序/握手协议、上下游交互
4. 内部结构与关键处理流程、异常与边界处理、配置与扩展性
5. 性能对齐方案：目标、关键指标、对齐依据、对比对象、验证方法
6. 实现风险、待确认问题与假设
7. 源码/配置索引

## 构建与运行（仓库既有命令）

```csh
# 全芯片构建
cd esl/TOP/top_Davinci && csh build_david_v200.csh

# 参考导出工程：构建 + 运行
cd esl/TOP/top_Davinci/export_dv200_12top_2bot
csh run.csh 0 make
csh run.csh 0 run [threads] [cycles]
```

仿真正常结束会打印 `whole system exit at cycles : <N>`（`export_dv200_12top_2bot/sim_main.cpp:50`），以此判断干净退出。

> 本机验证提示：直接执行 `./sim 50` 会因缺 `liblzma.so.0` 无法启动（该库在 `lib/` 下）；`run.csh:10` 会设 `LD_LIBRARY_PATH`，已实测 `csh run.csh 0 run` 等价命令 `LD_LIBRARY_PATH=$PWD/../lib ./sim 50` 正常打印 `whole system exit at cycles : 50`，详见 `06_aicore.md` §5.3。


`run.csh` 实际以 `USE_HBM_V121=1` 等宏构建，内存时序模型为 `HBM_121`（见 `05_memory_subsystem.md`）。



参考工程 `log/` 下已有各模块计数/带宽日志，可直接作为外部实现的「计数器口径」基线：

| 日志 | 关键内容 |
| --- | --- |
| `log/L2Log/L2Buf_*_state.txt` | Rx/Tx HA/NOC DAT/SNP/RSP 计数、nocredit/buf full、bank dispatch fail/succ |
| `log/HALog/HA_*_state.txt` | 总/分类 DDR 带宽、ChiPort tx/rx、压缩统计 |
| `log/CoalesceLog/coalesce_*_perf.txt` | 按端口的 tx/rx 子通道计数、64/128/256/512B 读写、bypass/coalesce 带宽、READ_*/WRITE_*/EVICT 分类、no credit |
| `log/3DioLog/3Dio_*_stats.txt` | 按端口/通道的 rx/tx/pipe buf 占用与 flit 计数 |
| `log/HBMCLog/HBMC_*_state.txt` | DRAMSim 读写带宽、效率、ECC/RMW、DMC 效率 |
| `log_ca/core*.wrapper_log.dump`、`core*_summary_log` | AI Core 启动参数与版本标签（`wrapper_log.dump`）、kernel 汇总（`core*_summary_log` 只在任务结束时写内容）。PMU 明细是 `core<id>.<subcore>_su_perf_summary_log`，但当前工程 `LOG.perf_rveccores=["veccore0"]` 且短跑无 kernel 结束，仓库内**没有**这类文件（详见 `06_aicore.md` §5.3 第 3、6 条） |

注意：仓库现有日志来自空载/短跑（带宽与大部分计数为 0），只能证明计数口径与日志格式，
不能作为性能目标值。性能对齐需先定义负载：AI Core 已定为 `case/mbtest_af01_nz_req256_stride512_tsize64512_rd903168_wr903168_loop1_atomic0`
（见 `06_aicore.md` §5.3 第 6 条、§6 决策 #7），其余模块见各自文档第 5 节。
