# 11 设计决策、待确认项与旧文档修正

> 本文记录文档集的**决策基线**（D）、**待确认项**（O）以及相对归档旧文档的**修正表**。
> 实现时以 D 为准；遇到 O 先按本文“当前口径”实现，拿到 ESL 实测后再更新。

## 1. 设计决策（D）

| ID | 决策 | 理由/依据 |
| --- | --- | --- |
| D1 | **唯一硬件基线 = `export_dv200_12top_2bot`** | 唯一跑通全芯片 af01 的工程（43120 cycles）；6top 不可运行 |
| D2 | 保真度分层：Ring/NoC、COC、3DIO/SLLC **周期精确**；AIC、HHA/L2Buf、HBM **功能级 + 固定延迟/带宽** | 用户目标：core 与 buffer/HBM 不做 cycle-accurate、不做 opcode 级 |
| D3 | HHA = **188**（94/bottom），DMC = **376**（×2）；bottom ring 的 96 个 HA port 不改变设备数 | `daw.cfg devCnt=188`；`HALog` 376 份；`L2Log` 378 份；容量自洽 |
| D4 | COC = **96**（8/top die），不是 16 | `SoC.cpp:169-176`；`CoalesceLog` 96 份；16 是 ring port 数 |
| D5 | 3DIO = **96 条链路**（48/bottom，8/top），RSP/DAT 2 子通道 = 128 B/flit；SLLC D2D = **28 条**（配置仅列 die0→die7，按双向物理链路实现），D2U = **0 条有效**（20 条配置指向未实例化 IO die） | `daw.cfg` 链路表；`3DioLog` 96 份；`soc_md.cfg` 无 IO die |
| D6 | HBM = **38.4 GB/s/pseudo-channel**，总 14.44 TB/s；DMC 接口 51.2 GB/s 不是 DRAM 有效带宽 | 32 bit × BL8 / 0.834 ns；`48BA_zhuque_hbm3_9600M.ini`；`01` A2 |
| D7 | 不实现 snoop/目录一致性；数据面只需 `ReadNoSnp` / `WriteNoSnp`（af01 占 ≥99%） | `p_device_attr_en=false`；COC 日志 `READ_NO_SNP`/`WRITE_NO_SNP_FULL` |
| D8 | AIC 不执行 ISA/opcode/`.bin`；block 级流量模型，af01 标定 `issue_interval=3` AIC cycles、`overhead=1932` | 43120 SoC cycles = 23100 AIC cycles = 7056×3+1932 |
| D9 | L2Buf 为 bufferless 模式：HHA↔L2Buf **4 条 direct-link**（port1/2 读，3/4 写/SNP/DAT） | `l2_bufferless_en=true`；`TL2Config.cpp:59-70`；`SoC.cpp:1116-1122` |
| D10 | HHA tag/L2 set 采用“功能等价 + 可标定”hash；L2Buf bank 采用 bit-exact 公式 | L2 命中率 0.018%，set 细节对总量影响小；bank 公式已从 `peekAddrBank` 提取 |
| D11 | 文档只保留中文；旧 6top 文档与 `en/` 归档，不再维护 | 用户选择“Chinese only”“archive legacy” |
| D12 | 不重建缺失工具（`tools/dv200_intlv`、`noc_hook`、`noc_trace`、`microbench_all`） | 仓库中不存在；验证改用配置/公式/日志分布 |
| D13 | 时间单位 ps；每时钟域独立 tick，跨域“源域发送 + 目标域延迟” | 避免浮点累计误差；与 ESL 两阶段语义对齐 |
| D14 | 配置解析失败即启动报错，不静默取默认值 | 防止 12top 数值被 6top 默认覆盖 |
| D15 | 不修改 `esl/MODEL`、`export_*` 的任何代码/配置；只写文档 | 用户约束 |

## 2. 待确认项（O）

| ID | 问题 | 当前口径 | 影响/下一步 |
| --- | --- | --- | --- |
| O1 | af01 的 18 个 `input_para_array` 只有第 1 个是全地址，其余是 `0x0/0x100/...` 偏移；`para_offset` 与 `hbm_para_offset_en=1` 的实际基址/步进 | 按 `AF01_L2_REPORT` 的有效数据流：输入 `0x90c0000000`，每 block 跨度 `0x1b9000`，读 903168 B | 影响 AIC 地址生成；需按 kernel/task 下发逻辑核对 |
| O2 | bottom ring 96 HA port vs 188 HHA（94/die）；DAW `G_L2`/`HHA_MAP_L2` 也是 94+94；port 表含 `0x702xx` 远端 | 设备数 188，ring port 96；按 DAW port 表查，不假设连续 | 可能有个别 port 未被设备使用；验收检查覆盖 |
| O3 | `parameter_base/msd.cfg` 的来源（旧文档称“本地改动”） | 先按文件值：3 窗口、376 way、sizeMsb 37/35/35 | 若与芯片原始配置不符，需替换并重跑地址自检 |
| O4 | af01 正常 43120 cycles vs trace run 40880 cycles | 以 43120 为主基线；40880 标为“历史参考、当前不可复现” | hook 缺失，无法复核 40880 |
| O5 | top `daw.cfg` 的 AIC 地址窗口只有 14 个（port 0x1-0xe），`manyring.csv` 有 20 个 CA port | 流量模型用 20 个 port；地址窗口不参与 AIC 选核 | 影响 AIC→COC 的地址归属；需确认 0x0/0xf-0x13 的窗口 |
| O6 | COC 同 line 不同 sector 的写是否扩展合并 | 默认关闭 `coalesce_wr_sector_extend_en`；只做完全匹配/子集合并 | 与 RTL 对照后再开；影响写合并率 |
| O7 | HHA `getPipeRamAddr`/`getDirSet` 的精确 pipe 位剔除（PG 配置、`m_pgRmBankCnt` 分支） | `09` §6.1 的 8 位 XOR 近似；af01 命中率目标 ±0.05pp | 若命中率偏差大，按 `hha_common.cpp:4171-4400` 复刻 |
| O8 | D2U 16 port/bottom、10 条连线/bottom（共 20 条）指向 die14/15，但 IO die 未实例化 | 不实现 D2U 数据面；保留空桩/计数 | 若启用 IO die，需补 D2U 链路与 SLLC 配置 |
| O9 | 3DIO 是否严格 store-and-forward；`p_dat_flit_merge_enable=false` 的边界 | 按 store-and-forward（整事务入 RX 再转发） | 若 ESL 显示 cut-through，延迟差 1 个 pipe 深度 |
| O10 | HBM 刷新/TDM 的等效带宽折损 | 默认 `refresh_overhead_ratio=0`；可选 0.03 | 若 ESL 平均带宽低 3%-7%，再打开 |
| O11 | AIC `issue_interval=3` / `overhead=1932` 是否适用于 af01 以外的 workload | 作为 af01 标定值；其他 workload 需重新标定 | 不影响功能正确性，只影响完成时间 |
| O12 | 功能级 L2 set hash 对 af01 写回量（9227）的敏感度 | 先按 `09` §6.1；写回量误差 ≤2% | 若偏差大，改用 bit-exact `getDirSet` |

## 3. 旧文档修正表

| 旧说法 | 正确值 | 依据 |
| --- | --- | --- |
| 每 die 16 个 COC | **8 个 COC**（16 是 ring port 数） | `SoC.cpp:169-176`；COC 日志 |
| HHA 192（96/die） | **188（94/die）** | `daw.cfg:41`；日志/容量 |
| L2 容量 3.84 MB/HA | **3,932,160 B/HA = 3.75 MiB**；188 个共 705 MiB | `hha.conf:367-369` 的 512×10×256×3；3.84 是旧文档单位混用 |
| 每 top die 20 个 AI Core | **10 个 AIC**（20 个 CA port，2 port/核） | `TopologyAndIDMap.cfg:85,89`；`port_cnt_per_aic=2` |
| HBM 307.2 GB/s/通道 | **38.4 GB/s/通道**（256 bit 是 DMC 接口，不是 DRAM 通道） | `48BA_...ini`；`hbm_dmc_clk=1.6` |
| HBM 总带宽 115 TB/s | **14.44 TB/s** | 376 × 38.4 |
| MSD 所有窗口 `sizeMsb=34` | **37/35/35**（逐窗口） | `TMsd.cpp:130-144` |
| 6top_1bot 是基线 | **12top_2bot 是唯一基线**；6top 不可运行 | 用户要求；`11` 旧文 |
| L2Buf 用 `parameter_base/L2Buf.csv` | 用 **`parameter_AI_bottom/L2Buf.csv`** | `SoC.cpp:595` |
| 3DIO 64 B/flit | **128 B/flit**（RSP/DAT 2×64 B） | `3Dio.cfg:44`；`3Dio.cpp:230-245` |
| SLLC 端到端 17 PHY 周期 | **19**（12top：cross 8+sync 3，sioe 1+sync 3，另计入队/解包/发送；见 `05` §3.3） | `sllc_d2d_common.toml:80-97` |
| D2U 有 16 条有效链路 | **0 条有效**（20 条配置连线指向未实例化的 die14/15） | `soc_md.cfg number_of_die=14` |
| D2D 配置为双向 56 行 | **28 行，均为 die0→die7**；外部实现按同一物理链路双向处理 | `daw.cfg sllc_d2d_link_connect` |
| `soc_md.cfg` 注释 `#top, bottom, io` 可信 | **不可信**；0=TOP，1=BOTTOM | `chi_common.h:67-73` |
| AIC 执行 `.bin`、需要 ISA 补丁 | 外部模型**不执行 `.bin`**；补丁只对 ESL 参考跑有效 | 用户目标；`AF01_L2_REPORT` §4 |
| COC 支持同 line 不同 sector 扩展合并 | **未确证，默认关闭** | O6 |

## 4. 证据分级与维护规则

- **仓库事实**：给 `file:line`；优先于任何旧文档。
- **实测**：12top 日志/报告（af01 43120、108.4 MB、0.018%）。
- **推导**：公式计算（38.4 GB/s、2251-2252 分布）；必须写出公式。
- **待确认**：无法在本仓库证实的，标 O 编号，不臆造。

修改本文档集时：

1. 数值只改 `01`，其他文档引用；避免多处复制。
2. 新增/修改映射公式，必须同步 `09` 的自检锚点。
3. 新增待确认项，分配 O 编号并在相关文档引用。
4. 不把旧 6top 数值带回新文档；需要历史对照时引用 `archive/legacy_6top/`。

## 5. 相关文档

- 基线：`01_system_config.md`
- 架构：`02_simulator_architecture.md`
- 周期精确模块：`03`、`04`、`05`
- 简化模块：`06`、`07`、`08`
- 映射：`09_interleaving.md`
- 验证：`10_verification.md`
- 归档说明：`archive/README.md`
