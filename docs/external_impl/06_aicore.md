# 06 AI Core：外部实现方案

> English version: `en/06_aicore.en.md`

## 1. 文档定位与证据分级

本文给出 DV200 AI Core（Davinci 核）**在 ESL 模型之外独立实现**（自研 CA 模型 / RTL + 行为模型 / 第三方核 IP）时需要的方案：
职责边界、对外接口、内部结构、性能对齐与风险。兄弟文档（01 buffer 层级、02 HA/HHA、03 COC、04 3DIO、05 Memory）见同目录
`docs/dv200_external_impl/README.md`。

**三分钟读法**：先读 §3.0（外部实现要实现的接口面速查）→ §6 决策项（7 项已全部确定）→ §8.4（验收顺序）。
其余章节是这三处的展开与证据；若只关心某个替换边界，直接看 §2.4 的两行替换表。

仓库中与 AI Core 相关的代码分层（仓库事实）：

| 层 | 位置 | 作用 |
| --- | --- | --- |
| SoC 例化 | `esl/MODEL/SoC_MP_1982/src/SoC.cpp:95-120`（TOP die）、`:280-291`（BOTTOM die，`ai_core_port_list` 为空时不例化） | 每个核创建一个 `TDavinciWrap`，绑定端口、STARS 同步、WFE、HSCB 回调 |
| 核包装 | `esl/MODEL/Davinci/include/TDavinciWrap.h`、`esl/MODEL/Davinci/src/TDavinciWrap.cpp:23-96`（构造）、`:168-181`（phase） | `ChiModule` 派生的 `work_phase`/`xfer_phase`；持有 `ChiWrapper` + `TEslIntf` + `core_wrapper` |
| 访问接口 | `esl/MODEL/Davinci/include/TEslIntfBase.h`、`esl/MODEL/Davinci/src/TEslIntf.cpp:25-56`（构造/ID 基） | 核与 NoC/内存交互的**事务级抽象接口**（见 §3.2）；其参数类型 `BIU_AICore_req_t` 只在 `esl/MODEL/Davinci/davinci_model_v350_supercube/src/common_inc/DavinciCommon.h:9-35` 定义。任务控制不走这里，走 `aic_top_wrapper`（§2.4） |
| 核模型 | `esl/MODEL/Davinci/davinci_model_v350_supercube/` | PEM 时序模型（`src/pem/unit/*`）+ 包装层（`src/model_wrapper/*`）；`ver_cfg.cpp:26` 把 `ASCEND910V200ES` 映射到 `davidV200_cloud_config.toml`（`aicore_type V200` 由 `TDavinciWrap.cpp:67-70` 选出，配置见 `parameter_AI_top/TopologyAndIDMap.cfg:14`） |
| 核配置 | `export_dv200_12top_2bot/etc/davidV200_cloud_config.toml` | Cube/Vec/SIMT/L1/UB/BIU 参数（`ver_cfg.cpp:26` 映射 `ASCEND910V200ES` → 该文件） |
| 包装参数 | `export_dv200_12top_2bot/parameter_AI_top/aic_chi_wrap.csv` | CHI 包装、AA、SMMU、buffer 深度、延迟 |

证据分级：

- **仓库事实**：代码、配置、日志可直接核对的内容。
- **外部实现建议**：为替换/对接实现给出的工程建议，不表示仓库已有实现。
- **待确认**：现有代码/配置不足以确定的项，见 §6。

## 2. 模块职责、实现边界与集成依赖

### 2.1 职责

一个 AI Core 在 DV200 中承担：

- 执行下发到该核的 kernel 任务（kickstart），维护 sub-core（Cube / Vector / SIMT）状态与 block 结束上报。
- 内部数据通路：BIU → L1 / L0A / L0B / L0C / UB，MTE1/2/3 搬移，Cube/Vector/SIMT 计算，Scalar 控制。
- 以 **Load/Store/Atomic** 形式访问芯片内存：经 `TEslIntf` → `ChiWrapper` → CHI（REQ/RSP/SNP/DAT）→ Ring。
- 可选 SMMU 地址翻译、MPAM/QoS 标记、cbusy 反压、L2 cache feature、部分写、flit 模式等属性透传。
- 与 STARS（任务调度/同步 flag）、HSCB（片上广播/消息）交互。

`SoC::create_die` 只按 die 类型分派三个建核入口：`AI_TOP_DIE → new_ai_top_die`、`AI_BOTTOM_DIE → new_ai_bottom_die`、
`IO_DIE → new_io_die`（`esl/MODEL/SoC_MP_1982/src/SoC.cpp:763-777`），其中 `new_io_die` **不建任何 AI Core**。
所以外部实现只需要覆盖 TOP（默认）或 TOP+BOTTOM 两种 die，IO die 上的 `aic_clk_frequency=2.4` 只是配置项、没有核实例去使用它。

### 2.2 实现边界

| 在边界内（外部实现要实现） | 在边界外（芯片/ESL 其他模块提供） |
| --- | --- |
| 指令取指、译码、执行流水；Cube/Vector/SIMT/MTE/Scalar 时序 | Ring / COC / L2 / HHA / SLLC（见 01–05 文档） |
| L1/L0/UB 的容量、bank 划分与访问延迟 | 真正的一致性维护（Home 语义在 HHA） |
| BIU 的 outstanding、tag/ROB、读写仲裁 | DDR/DRAM 时序（`HBM_121`） |
| 寄存器空间（SPR / 系统寄存器）与寄存器读写语义 | SMMU 页表存储与 TLB 管理（由核侧发起访问，SMMU IP 在核外） |
| 任务 kickstart / block 结束 / 空闲上报 | STARS 任务调度算法本身（核只上报/接收 flag） |

边界建议（外部实现建议）：保持“核 ↔ NoC”之间只有 `TEslIntfBase` 这一层语义接口与 CHI 端口，
内外都不引入额外的私有握手，这样与现有 ESL 的 `TDavinciWrap` 可以一一替换。

### 2.3 外部实现方式与集成依赖

**外部实现建议**（与仓库结构对齐的三种方式）：

1. **整核外部行为模型（推荐）**：实现等价于 `TEslIntfBase` 的接口类 + 自己的 `work_phase()/xfer_phase()`，
   内部可按功能级（不建流水）或周期级（对齐 §5 指标）实现。SoC 侧仅需把 `TDavinciWrap` 换成新包装类，
   `ChiWrapper` 与端口连接保持不变。
2. **RTL 核 + 芯片级 CA**：RTL 提供 BIU 端口；用 C++/SystemC 包装把 BIU 事务映射到 `TEslIntfBase`
   （或直接映射到 CHI flit，需自行实现 AXI→CHI 的属性转换）。**待确认** 外部 RTL 的 BIU 协议是否为 AXI 风格。
3. **第三方核 IP**：若其提供标准 AXI/CHI 从端口，需要额外提供 §3.3 所列的寄存器与任务接口适配；
   若仅提供功能 API，则只适用于功能验证，不能做性能对齐。

**构建集成（仓库事实）**：模块库由 `esl/MODEL/build_dv200_singleModule.csh`（`Davinci` 分支 `:109-127`）或
`esl/MODEL/build_one_module_worker.csh:46,49` 以 `PEM_MODEL=1` 编译；顶层 `export_dv200_12top_2bot` 只链接预编译库
（`Makefile:99-145`），`run.csh make` 不重建 `Davinci`/`SoC_MP_1982`（`run.csh:52-58` 只做 `copy_lib` + 顶层 `make`）。外部实现需替换 `libCuberWrapper.so`
（`TDavinciWrap`/`TEslIntf`）或 `libpem_davinci.so`（`core_wrapper`/PEM 核），并保持导出符号不变。

**集成依赖**：

- 拓扑（TOP）：AIC 是 AI_TOP_DIE 的 Ring 设备，端口 `0x0..0x13`（20 个）。`manyring.csv:5-25` 显示偶数端口接 ring0、奇数端口接 ring1，
  但在 ring0 一侧，端口 `0x0..0x8` 映射到本 ring 位置 0/2/4/6/8，`0xa..0x12` 映射到位置 0xb/0xd/0xf/0x11/0x13；ring1 侧位置为 0/2/4/6/8 与 0xb/0xd/0xf/0x11/0x13。
  外部实现只能依赖 `manyring.csv` 的逐条映射，不能按“端口号/2”推算 ring 内位置。
  `port_cnt_per_aic 2`（每个核 2 个端口），`ConnectDev AIC` 使用 `parameter_AI_top/ring_cfg/port_aic.toml`
  （`manyring.csv:7-27`）。端口是否作为 CA 端口由 `ai_core_ca_en` 决定：为 true 时 `ai_core_port_list` 拷入
  `m_aiCorePortCaList`，否则拷入 `m_aiCorePortTgList`（`chi_common.cpp:1635-1642`）。TOP 为 `ai_core_ca_en true`
  （`esl/TOP/top_Davinci/export_dv200_12top_2bot/parameter_AI_top/TopologyAndIDMap.cfg:112`），BOTTOM/IO 为 `false`（`esl/TOP/top_Davinci/export_dv200_12top_2bot/parameter_AI_bottom/TopologyAndIDMap.cfg:112`、
  `esl/TOP/top_Davinci/export_dv200_12top_2bot/parameter_AI_top/TopologyAndIDMap_IO.cfg:96`）。
- BOTTOM die：`ai_core_port_list` 为空（`esl/TOP/top_Davinci/export_dv200_12top_2bot/parameter_AI_bottom/TopologyAndIDMap.cfg:87`，整行只有注释掉的端口）且 `ai_core_ca_en=false`，
  因此 `m_aiCorePortCaList` 为空、`new_ai_bottom_die` 不建核。该函数（`SoC.cpp:280-291`）对列表中**每个端口建一个 `TDavinciWrap`**（`std::vector<uint32_t>(1, port)`），
  即每核 1 端口；要启用 BOTTOM 核需同时把 `ai_core_ca_en` 置 true 并给出端口表，不能用 TOP 的 `port_cnt_per_aic` 推 BOTTOM 的分组方式。
  另外 BOTTOM 的 `davinciId` 起点是 `(rankId × rankChipNum × aiDieNum + chipId × aiDieNum + dieId) × aicNum`（`SoC.cpp:285`），
  与 TOP 的 `chipId × aiTopDieNum × 每 die 核数` 不是同一公式；混用会让同一颗核在两个 die 上得到相同 `core_id`。
- 端口分组：`SoC::new_ai_top_die` 每 `port_cnt_per_aic`（=2）个端口例化一个 `TDavinciWrap`，即每核 2 个端口（`SoC.cpp:98-108`）。
- 端口数处理：`SoC::new_ai_top_die` 的循环上界是 `size() / port_cnt_per_aic`（整数除法，`SoC.cpp:103`），**没有显式断言整除**；
  余数端口会被静默丢弃（例如 21 个端口只会建 10 个核）。外部实现必须保证 `port_cnt_per_aic` 完全整除端口数。
- 核心编号：TOP 的 `davinciId` 从 `m_startCoreId` 起逐核递增出一个**连续区间**，不是 `aiCorePortCaList` 里的端口号
  （`SoC.cpp:99-108`）；该区间之后 `m_startCoreId` 再自增核数（`:135`），因此同一 die 上是 `[start, start+N)`，die 之间由
  `chipId × aiTopDieNum × N` 决定起点。外部实现的 `core_id/davinciId/端口` 三方映射必须按这个区间公式建表。
  公式里的量要按配置读，不能硬编码：`chipNum` 取 `soc_mp.cfg` 的 `number_of_chip`（本工程 `1`，`SoC_MP.cpp:248-251` → `SoC_MD.cpp:177`），
  `aiTopDieNum` = `soc_md.cfg` 的 `die_type` 中 TOP 类型（值 `1`）的个数（`SoC_MD.cpp:872-885`），`N` = 该 die 上的核数。
  **本工程实际生效的不是 `soc_md.cfg`**：`soc_mp.cfg` 的 `chip_type {1,0}`（`soc_mp.cfg:2`）让第一个 chip 走 `chipType==1` 分支，
  读的是 **`./soc_md_unions.cfg`**（`SoC_MD.cpp:146-153`），该文件**仓库里没有**；实测 `./sim 3` 打印
  `SoC unit rank0_chip0_type1_die0 Created` … `die13` 共 **14 个 die**（`type0` 12 个、`type1` 2 个；`type1` 即 unions 配置），
  最终 120 个核（`concurrency num is: 120`）。外部实现**不要照抄本文的 `soc_md.cfg` 数值**，
  应以运行时 `core<id>.wrapper_log.dump` 的实际核数与首核日志反推 `aiTopDieNum/chipNum`；`soc_md_unions.cfg` 的真实内容列为待确认（§6）。
- 时钟：`aic_clk_frequency` TOP = `1.5`、BOTTOM = `1.4`、IO = `2.4`（GHz）；`aic_to_ring_frequency_ratio` TOP = `1`、
  BOTTOM = `1.0909`、IO = `1`（配置位置与推导链见 §3.4；BOTTOM 的 AIC 与 Ring 不同频，覆盖 BOTTOM 时必须实现该频率比）。
  推导：`m_aicToRingPeriod = m_nocClkPeriod × m_aicToRingFrequencyRatio`（`chi_common.cpp:1613`），
  `ChiWrapper` 把它拷成 `m_nocIntfFlitPeriod`、把 `ring_to_aic_frequency_ratio` 拷成 `m_nocIntfCreditPeriod`（`TChiWrapCfg.cpp:41-42`），
  即 AIC→Ring 的 flit 与 Ring→AIC 的 credit 是两个独立配置项（BOTTOM 均为 `1.0909`、`ring_to_aic_frequency_ratio` 见 `TopologyAndIDMap.cfg:26`）。
  本工程 TOP 两者都是 `1`，可以忽略；换 die 时要分别读这两项，不能只抄 `aic_clk_frequency`。
- 核配置文件的**来源**（仓库事实，实测）：`core_wrapper::init_new_core_cfg()`（`core_wrapper.cpp:229-262`）先看环境变量 `CORE_SIM_CFG`：
  非空时把它**整体当路径**用（不再拼 `cfg_path_`），仍要经 `PemCfgPath::get_config_file_path()` 查找；为空时才用 `TDavinciWrap` 传入的
  `cfg_path_="./etc"`（`esl/MODEL/Davinci/src/TDavinciWrap.cpp:46`）拼成 `./etc/davidV200_cloud_config.toml`，再经同一条查找链
  （优先级依次为 `libpem_davinci.so` 所在目录 → `libpem_model_ascend910_9591.so` 所在目录 → `LD_LIBRARY_PATH` → `TOOLCHAIN_HOME` → 原样 →
  `./etc` → `../etc` → `./ace/csruntime/model/model_v310/etc/`，`esl/MODEL/Davinci/davinci_model_v350_supercube/src/common/common_utils/get_config_path.cpp:101-150`）。
  `CORE_SIM_CFG` 给绝对路径时**只**查该路径，不再走上述链。无论哪条链，最终找不到都返回空串，`ReadCfgFile` 失败后直接
  `PEM_ASSERT`（`Config file: %s`，`core_wrapper.cpp:247-252`），不会回退到别的副本。
  本机 `LD_LIBRARY_PATH=$PWD/../lib ./sim 1` 输出确认它取的是 `export_dv200_12top_2bot/etc/davidV200_cloud_config.toml`
  （`log_ca/core0.wrapper_log.dump` 首行 `Core 0 (CA) init with config file: .../etc/davidV200_cloud_config.toml` 同）。模块目录下另有一份 `esl/MODEL/Davinci/davinci_model_v350_supercube/etc/davidV200_cloud_config.toml`，
  与工程内那份**逐键一致**（1796 个 key 全等，仅换行符不同），但**本工程实际生效**的是工程内那份：`so 目录` 与 `LD_LIBRARY_PATH` 下都没有 TOML，到“原样”这一级命中相对路径 `./etc/...`，
因为运行时 cwd 就是 `export_dv200_12top_2bot`（`get_config_path.cpp:101-150` 第 5 条；实测 stdout 打印
`Config file [./etc/davidV200_cloud_config.toml] from current working directory`）。改参数请改工程内那份，模块目录那份只有在别处都找不到时才会被用到。
  日志目录同理可由 `CORE_LOG_PATH` 覆盖（`core_wrapper.cpp:282-286`），PMU 与核内日志路径可由 `CAMODEL_LOG_PATH` 覆盖（`pmu.cc:267-268`、`pem_log.cc:242-243`），默认 `./log_ca`。
- **版本门禁**：`aic_wrapper_ctx` 只对 `core_id == initial_core_id_` 打印 `SRC_RELEASE_TAG/CFG_RELEASE_TAG`，两者不一致直接 `PEM_ASSERT`
  （`pem_aic_core_utils.cc:242-257`）；即只有 `initial_core_id_` 那个核会做校验，其余核即使配置不匹配也不会报错，
  所以外部实现的多核验证不能只看“跑起来了”，必须看首核的 `wrapper_log.dump`。源码标签在 `esl/MODEL/Davinci/davinci_model_v350_supercube/src/version.h:7-8`
  （当前 `DavidV200_tag_BetaIsa14.2.0_20261019` / `8b45f7e593 l00951103`）。外部实现若换库但沿用旧配置，启动即断言失败，需同步 `Project.release_tag`。
- CHI 端口属性：`ChiWrapper` 读取 `parameter_AI_top/aic_chi_wrap.csv`（`chi_wrap_frequency 1.5`、
  `readOutstanding/writeOutstanding 1024`、`Cube_bus_size/Ring_bus_size 512`、`flitSize 9`、
  `deviceType AIDevice` 等）；解析器为 `esl/MODEL/SMMU/src/TChiWrapCfg.cpp`（`chi_wrap_frequency` 见 `:803-806`，
  周期 `m_chiWrapPeriod = 1/m_chiWrapFrequency` 见 `:53`）。字段含义注意区分（`TChiWrapCfg.cpp`）：
  `Cube_bus_size`/`Ring_bus_size` → `m_bitWidthOfFlitData`（`esl/MODEL/SMMU/src/TChiWrapCfg.cpp:912-916`），`AxiWidthInBit` → `m_bitWidthForAXI`（`:1072-1076`），
  `flitSize` → `m_flitSize`，并据此算 `m_cacheLineSizeInByte = 1 << flitSize` 与 `m_bitWidthOfMsgData = cacheLineSize × 8`；
  `deviceType=AIDevice` 会**强制** `m_awAckEn=true`（`TChiWrapCfg.cpp:818-823`，CSV 无关闭开关），使写路径 flit 数按 `AxiWidthInBit=512` 计
  （`TChiCaReqTxn.cpp:842-931`）
  （`esl/MODEL/SMMU/src/TChiWrapCfg.cpp:1063-1067`；本工程 `flitSize=9` → 512B cache line / 4096bit 消息数据宽度）。同一文件也承载 AA/SMMU 参数（前缀 `AA*`、`Smmu*`）。
- 核模型配置：`davidV200_cloud_config.toml`（可由环境变量 `CORE_SIM_CFG` 覆盖，见 `core_wrapper.cpp:238-247`）。
- 回调：STARS 同步（`attach_sync_cb`）、WFE（`attach_wfe_cb`）、HSCB（`attach_hscb_cb`），由 `SoC.cpp:111-119` 绑定（WFE / STARS 同步 / HSCB），`:120-121` 依次 `attach()`、`build()`。
- 编译：`PEM_MODEL` 宏选择 `TDavinciWrap`（`TDavinciWrap.cpp:9` 的 `#ifdef`）与 `CubeWrapper`（`CubeWrapper.h:7` 的 `#ifndef`），
  **必须定义**。实际由模块构建脚本 `make ... PEM_MODEL=1` 传入：`esl/MODEL/build_dv200_singleModule.csh:74,116,155`、
  `esl/MODEL/build_one_module_worker.csh:46,49`（`PEM_MODEL=1` 作为 make 变量，经 `esl/MODEL/Davinci/src/Makefile:19-23`、
  `esl/MODEL/SoC_MP_1982/src/Makefile:138-142` 转成 `-DPEM_MODEL`）。全芯片 `export_dv200_12top_2bot/Makefile` 本身不定义该宏，
  它只链接预编译的 `libCuberWrapper.so` / `libpem_davinci.so`（`Makefile:99-145` 的 `LIBRARIES`）。

### 2.4 可替换边界（仓库事实 + 外部实现建议）

外部实现真正需要替换的只有两处边界之一，二者都靠原位替换 `.so` 生效，SoC 侧 `SoC.cpp` 不感知：

| 替换点 | 库（`esl/TOP/top_Davinci/lib`） | 必须保持的导出符号 | 来源源码 |
| --- | --- | --- | --- |
| 整核替换（推荐，含挂接 `TEslIntf`） | `libCuberWrapper.so` | `TDavinciWrap` 15 个：构造/析构、`attach`、`build`、`reset`、`getAicPtr`、`getChiPort`、`attach_{sync,wfe,hscb}_cb`、`update_wfe_status`、`get/setLoopBackPressureLevel`、`work_phase`、`xfer_phase`；加 `TEslIntf` 的实现：`assign_core_id`、`FinishReq`、`canReceive{Rd,Wr}Req`、`receiveReq`、`canRecvAiWrDat`、`receiveWrDat`、`sendAiDbid`、`hasPopDat`、`popRDat`、`canRecvAtomicLoadDat`、`receiveAtomicLoadDat`、`pvRead`、`pvWrite`、`gqm_proc`、`dirSaveDump`、`dirPreload`、`checkDispatch`、`hasDispatch`、`popDispReq`、`getWakeUpSignal`、`update_wfe_status` | `esl/MODEL/Davinci/include/TDavinciWrap.h`、`esl/MODEL/Davinci/src/TDavinciWrap.cpp`、`esl/MODEL/Davinci/src/TEslIntf.cpp` |
| 仅替换 PEM 核（保留现有包装与 `TEslIntf`） | `libpem_davinci.so` | `core_wrapper::*`、`pem_aic_core::*`、`aic_top_wrapper::*`（`core_esl_inf` 决定调用哪个 `TEslIntf` 方法） | `davinci_model_v350_supercube/src/model_wrapper/*`、`src/pem/*` |

上表符号集已用 `nm -DC --defined-only` 对当前 `lib/` 下产物核对（命令可在 `esl/TOP/top_Davinci` 下直接复现）：

| 库 | 实测导出 | 明细 |
| --- | --- | --- |
| `libCuberWrapper.so` | `TDavinciWrap::*` 共 18 个符号 | 上表 15 个名字，其中构造与析构各有 2/3 个 ABI 别名（C1/C2、D0/D1/D2），`reset/getAicPtr/attach/build/work_phase/xfer_phase` 等各 1 个 |
| `libCuberWrapper.so` | `TEslIntf::*` 共 33 个符号 | 23 个成员函数名、展开 32 个符号（`receiveReq`/`FinishReq`/`sendAiDbid` 各 2 个重载，`popRDat` 4 个重载，构造 2 / 析构 3 个 ABI 别名）+ 5 个静态成员 `gqm_id_num/gqm_id_list/gqm_txn_map/gqm_wfe_list/gqm_data_list` |
| `libpem_davinci.so` | `core_wrapper::*` 15 个名字 | `core_wrapper`（构造）/`init`/`init_new_core_cfg`/`attach`/`build`/`tick`/`work`/`xfer`/`get_block_end`/`get_block_early_end`/`get_core`/`hscb_send_pld`/`attach_sync_cb`/`attach_hscb_cb`/析构 |
| `libpem_davinci.so` | `pem_aic_core::*` 29 个名字 + `aic_top_wrapper::*` 2 个弱符号 | `aic_top_wrapper` 只导出 `get_wrapper_ver`、`aiv_context_switch`（均为 `W`，即基类缺省实现），其余纯虚接口需由替换实现提供 |

注意 `TDavinciWrap` 的构造/析构 ABI 别名个数由编译器决定，外部实现应用同一编译器与同一头文件编译，并用
`nm -DC` 比对“名字集合”而非符号个数。

替换后仍需满足：

- `SoC.cpp:98-125` 的绑定顺序（`new_ai_top_die`，逐核循环）：`attach_wfe_cb` → `attach_sync_cb` → `attach_hscb_cb` → `attach()` → `build()`；
  `build()` 至少要产出 `getChiPort()` 可用的 CHI 端口，否则 `SoC` 端口连线失败；随后 `SoC.cpp:122-125` 用 `getAicPtr()` 注册到 STARS 与 HSCB。
- `getAicPtr()` 实际返回 `pem_aic_core*`（`TDavinciWrap.h:68`、`TDavinciWrap.cpp:162-166`），而 `SoC.cpp:122-123` 用
  `reinterpret_cast<aic_top_wrapper*>` 后交给 STARS 的 `assign_aic`，`:124-125` 又用它绑定 `aic_top_wrapper::hscb_send_pld`。
  该转换能成立的前提是 `pem_aic_core` **以 `aic_top_wrapper` 为第一、且唯一的基类**（`pem_aic_core.h:23`）。
  外部实现若引入多重/虚继承，`reinterpret_cast` 会得到错误的对象地址，必须改为 `dynamic_cast` 或调整 `SoC.cpp` 绑定处的类型契约。
  同时需提供 `aic_top_wrapper` 的纯虚接口：`tick/idle/thread_idle/kickstart/systemRead/systemWrite/hscb_send_pld/get_block_{end,early_end}/get_pmu_info/get_core`
  （`aic_top_wrapper.h:64-85`，共 12 个纯虚）；`:86-129` 的 `can_kickstart`、`set_flag`、`attach_{sync,hscb}_cb`、`get_wrapper_ver`、
  `get_cond_spr`、`aiv_context_switch`、`set_simt_param` 有默认实现，可按需覆写（`pem_aic_core` 覆写了 `attach_{sync,hscb}_cb/get_cond_spr/set_simt_param`，`pem_aic_core.h:60-75`）。
  SoC 侧有两处把对象**按 `aic_top_wrapper*`** 交给其它模块：① `assign_aic(reinterpret_cast<aic_top_wrapper*>(...), false)`
  （`SoC.cpp:122-123`），之后 STARS 只通过该基类指针调虚函数（如 `stars_wrapper.cpp:516-539` 的 `get_block_end/early_end`）；
  ② HSCB 回调绑定 `aic_top_wrapper::hscb_send_pld`（`SoC.cpp:124-125`）。**派生类的非虚同名函数不会被这两处调用**，
  外部实现必须让所有对外行为走 `aic_top_wrapper` 的虚函数。
- 构造函数签名 `TDavinciWrap(name, davinciId, portList, socCfg, SoC*)`（`SoC.cpp:106`），端口表长度必须等于
  `portCntPerAic`（TOP 为 2，`SoC.cpp:99-102` 直接取 `[0]`、`[1]`，多于/少于 2 都会越界或漏接）。
- **头文件 ABI 约束**：`SoC.cpp` 在编译期直接解引用 `TDavinciWrap::m_pChiWrapper`，因此 `esl/MODEL/Davinci/include/TDavinciWrap.h` 中的
  成员顺序（`:40-48`：`m_caPortIdList`、`m_socCfg`、`m_pDavinciTop`、`m_pChiWrapper`、`m_pEslIntf`、`m_pWrapParam`、`p_soc`，其中 `SoC` 只用 `m_pChiWrapper`）不能被外部实现改变；且 `SoC` 与 `TDavinciWrap`
  分属不同 `.so`（`libSoC.so` 定义 `SoC::new_ai_top_die`，`libCuberWrapper.so` 定义 `TDavinciWrap`），两者必须用同一份头文件编译，
  否则 `SoC.cpp` 会按旧偏移读到错误指针。同理 `m_pAA->associate_mpt` 落在 `libAA.so`（`nm -DC` 可证实），`ChiWrapper` 由 `libSMMU.so` 定义，外部实现不得改变这两者的类布局。
- 包装对象需保留可访问的 `m_pChiWrapper`：`SoC.cpp:128-131` 每核新建 `MultiPathTable`（`mpt_cfg.csv`）并调用
  `m_pChiWrapper->m_pAA->associate_mpt(...)`，MPT 关联失败会导致部分写/L1 多路径行为静默回退。


### 3.0 外部实现要实现的接口面（速查）

把 §3.1–§3.3 按“外部实现要写什么”压成一张表；细节仍在后文：

| 接口面 | 外部实现要提供 | 不可替代的对端 | 详见 |
| --- | --- | --- | --- |
| 包装层 ABI | `TDavinciWrap` 的 15 个方法 + 同名成员布局（`m_pChiWrapper` 偏移固定） | `SoC`（`getChiPort`/`getAicPtr`/`m_pChiWrapper` 三处硬依赖） | §2.4 |
| 核↔NoC 语义 | `TEslIntfBase` 的 27 个纯虚函数 + 虚析构（请求、数据、响应、PV、任务分发、dump；`pvDatInit` 只在 `ZPT_COMPRESS` 下编译，本工程不需要） | `ChiWrapper`（`libSMMU.so`）与 Ring | §3.2 |
| 核内任务控制 | `aic_top_wrapper` 的纯虚接口（`tick/idle/kickstart/systemRead/systemWrite/hscb_send_pld/...`） | STARS（通过 `assign_aic` 回调）、HSCB | §2.4、§3.3 |
| 寄存器 | 35 项 SPR 的读写语义 + DAW 16MB 窗口/子核解码 | DAW、STARS 下发 | §3.3 |
| 时序 | `work_phase`/`xfer_phase` 内的累积步进与握手门控 | `TUniSchd`（先全 `work` 后全 `xfer`） | §3.4、§8.2 |
| 日志/版本 | `log_ca/core<id>.wrapper_log.dump`、`core<id>_summary_log` 同名落盘 + 首核版本门禁 | 下游脚本、回归 | §2.3、§8.4 |

“不可替代的对端”一列意味着：外部实现只能改变自己这一侧，表格右侧的模块仍按仓库现有代码运行；
所以它们的类布局、线程模型、端口编号规则都自动成为外部实现的约束。

## 3. 对外接口

### 3.1 CHI 端口

- 每个核 `getChiPort(portId)` 返回 `chi_interface::CHIPort*`（`TDavinciWrap.cpp:145-148`）；
  2 个端口按 `SoC.cpp:99-101` 成对创建（TOP 的 `ai_core_ca_en=true`，故它们是 CA 端口）。
- 四通道 REQ/RSP/SNP/DAT，flit 级握手 + credit；子通道数由 `manyring.csv` 头部
  `sub_channel_cnt req 1 rsp 2 snp 1 dat 2`（TOP die）决定。
- 端口缓存（`parameter_AI_top/ring_cfg/port_aic.toml` 的 `[ini]` 段）：sharedBufferDepth REQ 13 / RSP 9 / SNP 13 / DAT 11，outputBufferDepth 9/9/9/14；
  同一文件的 `[common]` 段 `singleSplitEn/doubleSplitEn=false`、`splitBufferDepth=0`、`inLatency=0`、`outLatency=1`、`ejectCbusyEn=false`，即本工程不做 split，
  端口侧 egress 延迟 1，cbusy 注入不生效。这些是 **Ring 侧 NI 的参数**（`esl/MODEL/Ring/src/TNetworkInterfaceBase.cpp:97-119` 用 `m_splitBufferDepth` 建 split buffer），
  外部实现只在“直连 CHI”分支需要对齐它们；走 `ChiWrapper` 的分支不用管。
- 端口 flit 基本操作（仓库事实）：`CHIPort` 提供 `send_{req,rsp,snp,dat}(flit, sub_port_id)` / `get_*` / `peek_*` / `check_flit_valid(channel, sub_port_id)`
  与 `peek_credit/decrease_credit/send_credit(channel, sub_port_id)`（`esl/MODEL/chi_interface/include/CHIPort.h:91-108`）。
  `CHIReqInfo` 的字段为 `flit_{qos,tgtid,srcid,txnid,opcode,size,addr,ns,likelyshared,pcrdtype,memattr,snpattr,lpid,excl,expcompack,rsvdc}` 等
  （`esl/MODEL/chi_interface/include/chi_common.h:1822-1870`）；opcode 常量见 `chi_common.h:802-868`（`READ_NOSNP=0x4`、`WRITE_NOSNP_FULL=0x1d`、
  `WRITE_UNIQUE_PTL=0x18`、`PREFETCH_TGT=0x43` 等）。若外部实现选择方案 1 的“直连 CHI”分支，就必须自行按
  `TEslIntf → AxiReq → CHIReqInfo` 做字段映射（现有链路由 `esl/MODEL/SMMU/src/TPktGen.cpp:758,2187` 等处生成 opcode）。
  credit 流转：接收方 `send_credit()` 令 `RxXxxCredit++`，`CHIPort::do_update()` 再把对端计数搬到本端 `TxXxxCredit`（`esl/MODEL/chi_interface/src/CHIPort.cpp:72-95,243-253`）；
  `decrease_credit()` 在计数为 0 时直接 `assert`（`esl/MODEL/chi_interface/src/CHIPort.cpp:268-276`），所以外部实现发 flit 前必须 `peek_credit()>0`。
  credit 由对端（Ring 侧 NIXbar）发放：Xbar 在 `work_phase()` **每个 Noc 周期**调一次 `sendFlit()/sendCredit()/getFlit()`（`esl/MODEL/Ring/src/TNetworkInterfaceXbar.cpp:636-650`），
  `sendCredit()` 对每个端口/通道/子通道按 `peekCredit()>0` 决定是否 `chi_send_credit()`（`:802-840`）；不是一次性初始化，
  `peekCredit` 为 0 的那一路当周期就不发。
  仓库内**没有**静态 credit 表可查——外部实现不要假设固定深度，一律以运行时 `peek_credit()` 为准。
- 反压：`setLoopBackPressureLevel()` 透传到 `ChiWrapper::setLoopBackPressureLevel`（`esl/MODEL/Davinci/src/TDavinciWrap.cpp:155-159` → `esl/MODEL/SMMU/src/ChiWrapper.cpp:525`），供 loop-back 压测使用；
  getter `TDavinciWrap::getLoopBackPressureLevel()` 直接 `return 0`（`esl/MODEL/Davinci/src/TDavinciWrap.cpp:150-153`），`ChiWrapper` 本身也没有对应 getter，
  外部实现不要指望通过它读回当前级别。

CHI 包装中与外部实现直接相关的参数，**默认值与本工程配置值不同**，务必以 `aic_chi_wrap.csv` 为准：

| 参数 | `TChiWrapCfg.cpp` 默认 | 本工程（`parameter_AI_top/aic_chi_wrap.csv`） | 影响 |
| --- | --- | --- | --- |
| `SmmuChnlNum` | 1（`esl/MODEL/SMMU/src/TChiWrapCfg.cpp:404`） | 2（`csv:229`） | 请求/读数据通道号 0..1，越界触发 `assert` |
| `SmmuRDatSubChnlNum` / `SmmuWDatSubChnlNum` | 1 / 1（`TChiWrapCfg.cpp:406-407`） | 2 / 1（`csv:231-232`） | 读 4 槽、写 2 槽 |
| `SmmuDTlbEn` | false（`esl/MODEL/SMMU/src/TChiWrapCfg.cpp:393`） | true（`csv:225`） | 走 DTlb 查找路径；`SmmuDTlbDeep=32`、`SmmuDTlbLookupDelay=1` 同步生效（`csv:227-228`，解析见 `TChiWrapCfg.cpp:2600-2624`） |
| `SmmuRetryManyWaitResendCycle` | 1024（`esl/MODEL/SMMU/src/TChiWrapCfg.cpp:414`） | 256（`csv:239`） | 冲突重试等待 |
| `SmmuRetryManyCntThr` / `SmmuRetryManyQosThr` | 15 / 7（`TChiWrapCfg.cpp:416-417`） | 15 / 7（`csv:240-241`，解析见 `TChiWrapCfg.cpp:2672-2682`） | 同上 |
| `SmmuAwackDelay` | 0（`TChiWrapCfg.cpp:127`） | 1（`csv:133`，解析见 `TChiWrapCfg.cpp:973-976`） | 写应答延迟 |

- 频率关系：包装支持 `halfFrequencyEn` 开关（`TChiWrapCfg.cpp:2185-2189`），默认且本工程未配置为 `false`（`esl/MODEL/SMMU/src/TChiWrapCfg.cpp:277`），即 AIC 侧与 CHI 包装 **1:1**；
  若外部实现需要半频桥接，必须在 `aic_chi_wrap.csv` 显式开启并同步调整 §5 的带宽/延迟口径。

### 3.2 语义接口 `TEslIntfBase`（核 ↔ NoC 的事务层抽象）

声明见 `esl/MODEL/Davinci/include/TEslIntfBase.h`（核模型侧 `common_inc/TEslIntfBase.h` 是指向它的符号链接，构建脚本还会用前者覆盖它，见 §6）：
共 27 个纯虚函数（`TEslIntfBase.h:27-64`）+ 虚析构（`:24`），`ZPT_COMPRESS` 下的 `pvDatInit` 另算；接口里用到的 `BIU_AICore_req_t` 定义在
`esl/MODEL/Davinci/davinci_model_v350_supercube/src/common_inc/DavinciCommon.h:9-35`（25 个字段，全部有默认值），
而 `esl/MODEL/Davinci/include/` 里**没有**这个头文件的副本——外部实现若只依赖 `Davinci/include`，需要自行提供同一布局的结构体
（字段顺序/类型必须一致，因为 `TEslIntf::receiveReq` 按值读取这些字段）。

| 类别 | 接口 | 语义 |
| --- | --- | --- |
| 请求 | `canReceiveRdReq(chnl)` / `canReceiveWrReq(chnl)` | 端口是否可接收新请求（反压）。`chnl` 的上限是 CHI 包装的 `SmmuChnlNum`（`esl/MODEL/SMMU/src/TChiWrapCfg.cpp:2623-2626`，默认 1）；本工程 `esl/TOP/top_Davinci/export_dv200_12top_2bot/parameter_AI_top/aic_chi_wrap.csv:229` 为 **2**，越界会在 `ChiWrapper::canReceiveAIReq` 的 `assert(reqChnlId < size)`（`esl/MODEL/SMMU/src/ChiWrapper.cpp:630-634`）处失败。`TEslIntf.cpp:188-192,194-215` 中关于 0..3 四类读通道的注释是历史写法，本工程只有 0/1 |
| | `receiveReq(type, addr, size, chnl)`、`receiveReq(BIU_AICore_req_t*, chnl)` | 提交读/写/原子请求，返回 txnId。`type`：0 读、1 写、2 atomic fp32、3 atomic fp16；扩展重载支持 4 s16、5 s32、6 s8（映射 atomicType=1），7 bf16（映射 2）（`TEslIntf.cpp:224-243`、`:313-352`） |
| 写数据 | `canRecvAiWrDat(chnl)` / `receiveWrDat(txnId, chnl)` | 写数据通道握手：`receiveWrDat` → `ChiWrapper::pushWrDat(txnId, chnl, subChnl=0)`（`esl/MODEL/SMMU/include/ChiWrapper.h:235`、`esl/MODEL/SMMU/src/ChiWrapper.cpp:1426-1430`），**要求该槽位为空**，否则 `assert`；因此必须先用 `canRecvAiWrDat()` 确认可接收 |
| DBID | `sendAiDbid(chnl)` / `sendAiDbid(AxiRsp&, chnl)` | 返回数据 buffer id；队列空时返回 `uint32_t(-1)`（`esl/MODEL/SMMU/src/ChiWrapper.cpp:1450-1457,1466-1473`），外部实现需判 `-1` |
| 读数据 | `hasPopDat(chnl)` / `popRDat(...)`（4 种重载） | 读/写数据缓冲区按下标展开：读 `SmmuChnlNum × SmmuRDatSubChnlNum`、写 `SmmuChnlNum × SmmuWDatSubChnlNum`（`esl/MODEL/SMMU/src/ChiWrapper.cpp:94,174`）。本工程为 `2×2=4` 个读槽、`2×1=2` 个写槽（`esl/TOP/top_Davinci/export_dv200_12top_2bot/parameter_AI_top/aic_chi_wrap.csv:229,232-233`），`datChnlId` 有效范围分别是 0..3 / 0..1（`esl/MODEL/SMMU/src/ChiWrapper.cpp:1964-1965` 注释：4 rDat 时 `01=sp`、`23=tp`）；此外`popRDat` 返回 txnId；`AxiRsp` 版填充 `m_datId/m_datSize/m_txnId/m_exclRtnState/m_cbusy/m_cbusy_src`（`esl/MODEL/SMMU/src/ChiWrapper.cpp:1962-1978`）；另 3 个便捷重载分别只回传 datId、datId+datSize、datId+datSize+cbusy（`TEslIntf.cpp:418-457`）。**队列空时 `ChiWrapper::popRDat` 直接 `assert`**（`esl/MODEL/SMMU/src/ChiWrapper.cpp:1966`），调用方必须先 `hasPopDat()` |
| | `hasPopDat(chnl)` | 只探测不消费，返回该读通道数据队列是否非空（`TEslIntfBase.h:43`、`TEslIntf.cpp:412-415`）；`chnl` 与 `popRDat` 的 `datChnlId` 同义 |
| 原子 | `canRecvAtomicLoadDat()` / `receiveAtomicLoadDat(txnId)` | 原子 load 返回。注意 `receiveReq` 里 `m_isAtomicLoad` 先被置 `m_atomicType=1`，但随后的 `switch(type)` 会用 `type=0/1` 覆盖为 0（`TEslIntf.cpp:315-355`），外部实现不要指望 `type=0 + m_isAtomicLoad` 得到预期的原子类型（见下方最小请求契约第 3 条） |
| 响应 | `FinishReq(...)`（2 种重载） | 按 AIC 频率调用，取回读/写响应 |
| PV | `pvRead` / `pvWrite` | 后门访问：命中 AIC SPR 地址时直接读写该核寄存器，否则转 HHA PV 通路（`TEslIntf.cpp:158-181`） |
| 其他 | `gqm_proc`、`dirSaveDump`、`dirPreload`、`checkDispatch/hasDispatch/popDispReq`、`getWakeUpSignal` | **GQM 在核侧不透传**：`core_esl_inf::gqm_proc` 只做空指针保护，对 `TEslIntf::gqm_proc` 的调用被注释掉（`core_esl_inf.cpp:171-183`），本工程 GQM/GCC 语义不起作用；`dirSaveDump/dirPreload` 走 `m_pFuncCollector` 下发到 AA/SMMU 侧，`getWakeUpSignal` 直接转发到 `m_socCfg.m_pFuncCollector`（`TEslIntf.cpp:502-505`）。`checkDispatch/hasDispatch/popDispReq` 为任务分发：**注意** `checkDispatch()` 会 `pop` 队首分发请求（`TEslIntf.cpp:479-490`），`hasDispatch()` 只探测不消费（`:491-494`），`popDispReq()` 取原始 `CHIReqInfo`（`:496-500`）；`core_wrapper::xfer()` 每轮调 `checkDispatch()`（`core_wrapper.cpp:190`），外部实现勿用 `hasDispatch()` 替代，否则请求不被消费、反复触发 |
| 压缩（可选） | `pvDatInit(dev_id, addr, size, data)`（`TEslIntfBase.h:64`，仅 `#ifdef ZPT_COMPRESS`） | ZPT 压缩数据初始化，实现体转发到 `m_socCfg.m_pFuncCollector->pvDatInit`（`TEslIntf.cpp:507-512`）。**本工程未启用**：`env_david_v200.csh:48` 设为 `USE_ZPT_COMPRESS_ENV "false"`，已构建的 `libCuberWrapper.so` 也确实没有导出该符号（`nm -DC` 为空）；外部实现可暂不实现，除非显式打开 ZPT |

`BIU_AICore_req_t` 字段（`esl/MODEL/Davinci/davinci_model_v350_supercube/src/common_inc/DavinciCommon.h:9-36`）决定请求属性透传：
`type/addr/dataSizeInByte/masterID/BIUSmmuMasterID/BIUSmmuFlag/sysControlBits/rdDstId/mpam_id/device_id/partial/axiId/qos/
isExclusive/m_isAtomicLoad/isL2cacheFeatureEn/L2cacheFeatureSize/nd2nz_qos/flit_bufferSize/flit_beSize/rswCtrlBit/
eodCtrlBit/l1p5CacheCtrl/l1p5CacheInvCtrl/l2_extend_size/early_comp_ctrl`。
`m_chipMasterNum = rankChipNum × (aiTopDieNum × AIC 端口数 / portCntPerAic + nlPortList.size())`（`TEslIntf.cpp:32`；`nlPortList` 是 UB 的 G_NL_MST 端口表，本工程 20 个，见 `esl/TOP/top_Davinci/export_dv200_12top_2bot/parameter_AI_top/daw.cfg:124`）。


**字段消费矩阵（仓库事实，外部实现最容易踩的坑）**：核内 BIU 在 `updateAiCoreRequestInfo()`（`esl/MODEL/Davinci/davinci_model_v350_supercube/src/pem/unit/biu/pem_biu_defines.h:167-229`）
填写 `BIU_AICore_req_t`，而 `TEslIntf::receiveReq(BIU_AICore_req_t*, chnl)`（`TEslIntf.cpp:269-390`）只把下列字段搬进 `AxiReq`：

| `BIU_AICore_req_t` 字段 | 在 `TEslIntf` 中 | 下游效果 |
| --- | --- | --- |
| `addr` / `dataSizeInByte` / `masterID` | 透传 | `AxiReq.m_addr` / `m_dataSizeInByte` / `m_masterID`。核内 `masterID = (chan==CHAN_MTE) ? 0 : thread_id`（`pem_biu_defines.h:205`），`device_id = thread_id`（`:223`）：两者在同一条请求里通常相等，但语义不同（`device_id` 才决定 `m_reqType`/AIV 标记），外部 BIU 不要合并成一个字段 |
| `type` | 转 `m_isRd`/`m_atomicType`（0 读、1 写、2 fp32、3 fp16、4 s16、5 s32、6 s8、7 bf16，其余 `assert`；注意 `m_isAtomicLoad` 未参与分派） | CHI 读写/原子类型。外部 BIU 可直接填 5 表示 atomic load（核内 `updateAiCoreRequestInfo` 对 `atomicLoad_` 就是这样置 `type=5` 并置 `m_isAtomicLoad`，`pem_biu_defines.h:226-229`） |
| `device_id` | 透传 `m_deviceId`，并派生 `m_reqType = 0 / 1 / 2`（0、1/2、其他；`TEslIntf.cpp:284`） | `m_deviceId` 是 SMMU 统计与 `TCubeTxnMgr` 取 master 号的索引（`TChiCaReqTxn.cpp:280`、`TCubeTxnMgr.cpp:470`）；`m_reqType==1` 时 flit 打 AIV 标记（`TPktGen.cpp:324`） |
| `mpam_id` / `axiId` / `partial` / `isExclusive` / `m_isAtomicLoad` / `L2cacheFeatureSize` / `rswCtrlBit` / `flit_bufferSize` | 透传 | 进 CHI 请求属性（`TChiCaReqTxn.cpp:293-308`）。其中 `partial` 由核内按对齐规则生成：`size>512` 一律非 partial；64/128/256/512 且地址对齐时为 `isPatialWr`；其余（未对齐或非典型尺寸）强制 partial=true（`pem_biu_defines.h:211-221`）——外部 BIU 必须复刻该规则，否则部分写语义不一致 |
| `BIUSmmuMasterID` / `BIUSmmuFlag` | **不读取** | 核内由寄存器 `v_reg[thread_id]` 经 `getSmmuMasterId/getSmmuFlag` 生成（`pem_biu_defines.h:208-209`），不是外部填的 |
| `sysControlBits` / `rdDstId` | **不读取**（注意：这是 `updateAiCoreRequestInfo()` 给 BIU 内部填充的语义，不是外部可传的接口字段） | 核内把二者固定置 0（`esl/MODEL/Davinci/davinci_model_v350_supercube/src/pem/unit/biu/pem_biu_defines.h:210-211`）。虽然 `AxiReq` 有 `m_readMode/m_rdDstId` 并在 `TChiCaReqTxn::build` 里接收（`TChiCaReqTxn.cpp:290,362`），但 `TChiCaReqTxn` 之后对 `m_rdDstId` 只有日志打印（`TCubeTxn.cpp:857`）。旧路径 `CubeWrapper::receiveReq` 会把它们透传（`esl/MODEL/Davinci/src/CubeWrapper.cpp:227,230`），但 `PEM_MODEL` 构建不走该路径 |
| `qos` / `nd2nz_qos` / `flit_beSize` / `eodCtrlBit` / `l1p5CacheCtrl` / `l1p5CacheInvCtrl` / `l2_extend_size` / `early_comp_ctrl` / `isL2cacheFeatureEn` | **不读取** | 只在核内用于 BIU 仲裁/分流，或从未被下游消费 |

说明 `L2cacheFeatureSize` 并不只是“提示”：`TChiCaReqTxn::initRdReq/initWrReq` 按它选择 CHI 命令——
`NORMAL_FIRST_VICTIM/NORMAL_LAST_VICTIM/NORMAL_PRESISTENT`（源码拼写） → READ_NOSNP / WRITE_NOSNP（FULL 或 PTL）；
`NORMAL_PRFETCH` → **PREFETCH_TGT**；`NOT_ALLOC_KEEP` → READ_NOSNP 且强制 `m_isForceHome=true`；`NOT_ALLOC_CLEAN` → 可缓存时 `READONCE_CLEANINVALID`、否则 `READ_NOSNP`；
`NOT_ALLOC_DROP` → 可缓存时 `READONCE_MAKEINVALID`；未知编码在 `default` 分支**被改写为 `NOT_ALLOC_KEEP`** 并走 READ_NOSNP（`TChiCaReqTxn.cpp:422-470`）。
附带两条本工程配置下的硬约束（仓库事实）：① `TChiCaReqTxn::init` 中 `if (m_pChiReq->m_isAtomicLoad) assert(!m_pChiReq->m_isRd);`
（`esl/MODEL/SMMU/src/TChiCaReqTxn.cpp:401-406`，`m_isAtomicLoad` 是 `AxiReq` 字段，由 `TEslIntf.cpp:287` 透传）——
外部实现若把 atomic load 发成 `m_isRd=true`，整机直接 assert 退出（`m_isAtomicLoad` 独立于 `type`/`m_atomicType`，不会被上表 `switch` 覆盖）；
② `m_4KBHeadRef≠0` 时会按 `4096/2048/1024/512` 合并连续请求（`TChiCaReqTxn.cpp:365-374`），该字段只由 CHI 包装的 `Smmu4KBTestEn` 测试分支产生
（默认 `false`，`TChiWrapCfg.cpp:400-401`，`ChiWrapper.cpp:1862-1875`），本工程未在 `aic_chi_wrap.csv` 中开启，外部实现不必实现合并，但**不要**自行填非 0 值。
写路径另有 `NORMAL_REDUCE`、`NOT_ALLOC_REDUCE`、`NOT_ALLOC_PRE_WRITEBACK`（→`CLEAN_INVALID`）、`NOT_ALLOC_PRE_INVALID`（→`MAKE_INVALID`）等分支。
另注意 `INTER_DOMAIN_SHARE_*` 在“可缓存且可分配”时会对同一请求 push 两个命令（`PREFETCH_TGT` + `READ_ONCE`），即产生两个 CHI 请求（`TChiCaReqTxn.cpp:476-491`）。
因此外部实现填错该字段，会造成 CHI 命令类型错、预取误触发或一笔请求变成两笔。

结论（外部实现建议）：若外部实现在 `TEslIntf` 之下，只有上表“透传/转换”字段有意义；若外部实现自己组装 `AxiReq` 直接调
`ChiWrapper::receiveAIReq`（`esl/MODEL/SMMU/src/ChiWrapper.cpp:571-582`，只入队并返回 `axiId`），则必须按上表的 `m_reqType`/`globalId` 规则自行构造，
否则 AIV/AIC 分流与 SMMU 统计会错。`globalId = (++m_reqId) × m_chipMasterNum + core_id`（`TEslIntf.cpp:311-313`）。
**待确认**：`isL2cacheFeatureEn`、`l2_extend_size`、`early_comp_ctrl` 在完整芯片语义中是否应影响 CHI 属性（当前模型未消费）。
另外一条仓库事实：`ChiWrapper::receiveAIReq(chi_interface::AxiReq req, ...)` 是**按值**接收，且只做入队并 `return req.m_axiId`（`ChiWrapper.cpp:571-582`），
不会重新生成 `txnId/globalId`，也不会校验“同一 txn 是否已存在”。因此直接调用它的外部实现必须自己保证这三件事，否则 Ring 侧的 txn 追踪会串号。
**返回值语义**：`receiveReq(BIU_AICore_req_t*, chnl)` 的返回值就是 `BIU_AICore_req_t::axiId`（`pem_adapter.cc:600-648` → `pem_biu_defines.h:177` `axiId = req->gid`），
而 `AxiReq` 里真正用于 CHI 追踪的是 `m_globalId`（`TEslIntf.cpp:311-313`）；`txnId` 只是 `axiId` 的别名，模型里 `axiId` 由核内 payload 的 `gid` 给出。
外部实现若自行产生 `axiId`，必须保证同一时刻在飞请求内唯一，并且与 `FinishReq`/`popRDat` 回报的 id 能对应上。

**外部实现最小请求契约**（把上面两张表压成可直接编码的规则，按 `receiveReq(BIU_AICore_req_t*, chnl)` 路径）：

1. `txnId = (m_reqId+1) × m_chipMasterNum + core_id`（`TEslIntf.cpp:311-313`，模型里 `core_id` = 该核 davinciId），全局唯一；若外部实现改为 `(++m_reqId) × ...` 语义等价，但必须保持“同一请求 ID 在 work/xfer 两段之间不重号”；`m_chipMasterNum` 只随核心数/UB NL 端口数变化（§3.2）。
2. `chnl ∈ [0, SmmuChnlNum)`（本工程 0/1），`datChnlId ∈ [0, 2×SmmuRDatSubChnlNum)`（0..3），写槽 0..1；越界即 `assert`。
3. `type` 只接受 0..7，其它值直接 `assert`（不返回错误码）。`m_isAtomicLoad=true` 时先置 `m_atomicType=1`，但随后 `switch(req->type)` **无条件覆盖**：
   `type=0` 会被覆盖成 `m_atomicType=0`（即原子 load 标记被抹掉），`type=1`（写）同样为 0。但 `m_isAtomicLoad` 本身是独立字段，不会被覆盖，
   `TChiCaReqTxn::init` 只看它（并断言 `!m_isRd`，§3.2 上表后的说明）。因此“原子 load”在模型里只可能是 `m_isAtomicLoad=true && type∈{2,4,5,6}`（`m_atomicType=1`），
   `type∈{3,7}` 会得到 `m_atomicType=2`；`type=0` 配 `m_isAtomicLoad=true` 与 `type` 语义冲突，外部实现不要这样发（**待确认**：该组合以核心 ISA 的原子 load 定义为准）。
4. 读请求发出后，数据按 `hasPopDat(chnl)` → `popRDat(...)` 取；写请求先用 `canRecvAiWrDat(chnl)`，再 `receiveWrDat(txnId, chnl)`（`pushWrDat` 槽位非空即 `assert`）。
5. `sendAiDbid` 可能返回 `-1`，不能直接当作合法 buffer id。
6. 若自行组装 `AxiReq` 调用 `ChiWrapper::receiveAIReq`（`esl/MODEL/SMMU/src/ChiWrapper.cpp:571-582`），必须自己填 `m_isRd/m_atomicType/m_reqType/m_deviceId/m_addr/m_dataSizeInByte/m_masterID/m_axiId/m_globalId`，
   并自己维护 `txnId ↔ axiId` 映射与 outstanding 统计（`TEslIntf` 的计数不会替你更新）。
   `m_masterID` 由 `TEslIntf` 透传后不进 CHI flit：SMMU 只用它作 `m_pTransReq->m_mstId`（`TChiCaReqTxn.cpp:334`）和 CHI 请求字段
   （`:279`，后续 CHI 请求以 `m_deviceId` 为准），所以外部实现 **`m_masterID` 与 `m_deviceId` 保持模型值即可**，不要用它承载 core id。


### 3.3 寄存器与任务接口

- 地址空间（仓库事实，注意两套口径）：
  - `CubeWrapper` 常量：`s_davinciRegBaseAddr = 513GB`、`s_davinciRegSize = 1MB`，`base = 513G + coreId*1MB`（`CubeWrapper.h:58-59`）。
  - DAW 实际映射：`Cube_DAW_entry (AIC, 0, 0x000001d80000000, 0x000001d80ffffff, ...)` 起，**每核一个 16MB 窗口**，
    子核号 = `(addr - start) / 0x10000`（`esl/TOP/top_Davinci/export_dv200_12top_2bot/parameter_AI_top/daw.cfg:128-130`；`esl/MODEL/Utility/TDaw.cpp:4433-4448` 的 `checkAicSprAddr`）。
  - 因此：`0x10000` 粒度是“子核/SIMT 域选择”，`0x400000`（4MB）是传给核模型的掩码（`TEslIntf.cpp:166,181`、`SoC.cpp:2293,2300` 的 `& 0x3fffff`）。
    外部实现必须按 DAW 的 16MB 窗口 + 子核号解码，若只按 1MB 建窗口，core≥1 的寄存器访问会落到错误核。
- 访问路径（两条路径的地址变换**不一致**，外部实现需按各自路径实现）：
  - 核侧 `TEslIntf::pvRead/pvWrite`（`TEslIntf.cpp:158-185`）：`checkAicSprAddr` 命中 → `systemRead/systemWrite(addr & 0x3fffff, ..., subcore_id)`；
    `subcore_id` 由 DAW 单独算出，地址里仍保留低位偏移。
  - SoC 侧 `SoC::aic_spr_read/aic_spr_write`（`SoC.cpp:2285-2308`）：`systemRead/systemWrite((addr - subcore_id * 0x10000) & 0x3fffff, ...)`，
    先扣掉子核偏移再掩码。
  - DAW 查表：`TDaw::checkAicSprAddr` 按 `AIC` 类型窗口 `[start, end)` 匹配，`port_id = m_portList.front() | (dieId << 16)`，
    `subcore_id = (addr - start) / 0x10000`（`esl/MODEL/Utility/TDaw.cpp:4433-4447`）。注意 `port_id` 低 16 位是相对本 die 的端口号，
    **dieId 有效时它不等于全局 `ai_core_port_list` 里的端口号**；外部实现必须用 `(dieId, port)` 联合定位核。
  - `pem_aic_core::systemRead/Write` 用传入地址**直接查** `spr_reg_list_`（`esl/MODEL/Davinci/davinci_model_v350_supercube/src/model_wrapper/aic/pem_aic_core.cc:179-210`）。
    `0x20000000 PREV_TASK_DONE` 经任一 `& 0x3fffff` 折叠后变为 `0x0`，而 `0x0` 不在 35 项 SPR 表中，因此经这两条路径访问会返回 `1ULL` 并打印
    `unknown address`；这条路径当前不会被 STARS 使用（STARS 的寄存器写走 `CubeWrapper::procDispatchReq` → `writeRegister` 直读通路，`CubeWrapper.cpp:259-272`）。外部实现若保留 `& 0x3fffff` 掩码，
    必须显式决定 `PREV_TASK_DONE` 的映射方式（建议：先按 DAW 扣 `start` 得到核内偏移，再查表，不先掩码），并保证两条路径结果一致。
- SPR 表：`aic_wrapper_ctx::init_spr_map()` 固定注入 35 个地址（`esl/MODEL/Davinci/davinci_model_v350_supercube/src/model_wrapper/aic/pem_aic_core_utils.cc:496-533`），完整列表：

  | 地址 | 名称 | 地址 | 名称 |
  | --- | --- | --- | --- |
  | `0x80` | PC | `0x88` | PARA_BASE |
  | `0x90` | BLOCKID | `0x92` | BLOCKDIM |
  | `0x94` | THREAD_ID | `0x96` | THREAD_DIM |
  | `0x98` | SUBBLOCKID | `0x9A` | SUBBLOCKDIM |
  | `0x9C` | DATA_SIZE | `0xA0` | STACK_PHY_BASE |
  | `0xC8` | GROUPID | `0xCC` | GROUPBLOCKID |
  | `0xD0` | DATA_MAIN_BASE | `0xD8` | DATA_UB_BASE |
  | `0x700` / `0x704` | AIC_ERROR_0 / _1 | `0x760` / `0x764` | AIC_ERROR_2 / _3 |
  | `0x780` / `0x790` | AIC_ERROR_4 / _5 | `0x1200` | SYS_VA_BASE |
  | `0x5100` | STATUS | `0x5108` | COND |
  | `0x5110` | ARCH_VER | `0x5118` | COREID |
  | `0x5140` | ONLY_COREID | `0x5148` / `0x5150` | IPC_REG_0 / _1 |
  | `0x5158` / `0x5160` | IPC_REG_2 / _3 | `0x5168` / `0x5170` | IPC_SCB_0 / _1 |
  | `0x5178` / `0x5180` | IPC_SCB_2 / _3 | `0x20000000` | PREV_TASK_DONE |

  这 35 项是模型实际读写的子集；启动/结束寄存器超出该子集的完整语义仍**待确认**（需 ISA 手册）。外部实现必须先实现这张表，
  其中 `0x20000000 PREV_TASK_DONE` 的语义可由模型确认：写入即 `seq_->update_task_status()`（`esl/MODEL/Davinci/davinci_model_v350_supercube/src/pem/unit/sc/sc.cc:270-272`，标量通路）
  或 PV 的 `PvCcu::exec_wait_prev_task` 读 `0x1` 放行、随后写回 `0x0`（`esl/MODEL/Davinci/davinci_model_v350_supercube/src/pv/unit/ccu/pv_ccu.cc:927-937`），即“上一 task 已完成”握手位。
  `Seq::update_task_status()` 只在 `(status0=1,status1=0)` 或 `(status0=0,status1=1)` 两种状态间翻转，其余情况直接 `PEM_ASSERT("illegal task status!")`
  （`esl/MODEL/Davinci/davinci_model_v350_supercube/src/pem/unit/seq/seq.h:64-73`）；因此 STARS 必须严格按“一个 task 一次写”的节奏写该寄存器，重复或多写会让模型断言退出。
  否则 `systemRead/systemWrite` 会走 unknown 分支（§4.3）。
- 任务：`core_wrapper::xfer()` 中 `core_esl_inf_->checkDispatch()` 置 `can_dispatch_`，
  下一次 `work()` 调 `core_->set_ks_flag(true)`（`core_wrapper.cpp:162-197`）；注意该 flag 只影响 `can_kickstart()` 查询，`kickstart()` 本身不检查（见 §4.2）。
   任务结束经 `get_block_end/early_end` 上报。
- sub-core：Cube/Vector/SIMT（`PemSimt`），`cube_core_num=1`、`vec_core_num=1`、`simt_flag_en=1`
  （`esl/TOP/top_Davinci/export_dv200_12top_2bot/etc/davidV200_cloud_config.toml:71-84`）。
- `0x5118 COREID` / `0x5140 ONLY_COREID` 的初值由 `aic_wrapper_ctx::init_core_spr()` 在建模时写入（`pem_aic_core_utils.cc:622-645,571-610`），
  且都是**全局子核编号，不是芯片核号**：`COREID = die_idx × num_aic × 每核 cube 子核数 + dev_core_id × 每核 cube 子核数 + subcore_id`，
  `dev_core_id = core_id % num_aic`；Vector 子核的 `COREID` 另外整体偏移 `num_die × num_aic × 每核 cube 子核数`，
  但 `init_core_spr()` 只写 `COREID`（`:630`），**从不初始化 `ONLY_COREID`**；`ONLY_COREID` 仅在掩码 `BIT16_MASK` 下可写（`pem_reg.h:174`），由核内 ISS 队列读取（`esl/MODEL/Davinci/davinci_model_v350_supercube/src/pem/unit/ccu/pem_issque.cc:511`），初值即 0。外部实现需与 STARS 确认 `ONLY_COREID` 的预期来源，不能假定它等于 `COREID`。
  STARS/驱动按这套编号下发 block，外部实现若自行分配 `COREID`，多 die 或混排 Cube/Vector 时会算错 BLOCKID/线程域，必须复刻该公式。

### 3.4 时序/握手

驱动模型（仓库事实）：

```
TDavinciWrap::work_phase()  → ChiWrapper.work() + core_wrapper.work()
TDavinciWrap::xfer_phase()  → ChiWrapper.xfer() + core_wrapper.xfer()
core_wrapper::work()        → while (self_period_work_cnt_ <= ref_period_cnt_) adapter_->work(); core_->work();
                              self_period_work_cnt_ += self_period_
core_wrapper::xfer()        → 同上；每轮 checkDispatch() → can_dispatch_ → 下一轮 set_ks_flag(true)
pem_aic_core::work()        → 非并行：仅 initial_core_id_ 的核 tm_step()（pem_aic_core.cc:86-90）；
                              ESL 并行（本工程实测路径）：TICK_SYNC → tm_work(thd_id)（:101-110），仅 core_id_-initial_core_id_==thd_id_ 的核执行；
                              FREE_RUN 分支（:92-100）在 esl_env=true 下不可达
```

- 全芯片调度顺序（仓库事实）：`sim_main.cpp:28-47` 每个周期调 `EslTop::tick()`（`esl/MODEL/EslTop_1982/src/EslTop.cpp:61-66`），
  由 `TUniSchd::tickUnits()`（`esl/MODEL/ParSim/src/TUniSchd.cpp:298-330`；多线程时走 `tickWorkThread()` 的 `START_WORK`→`START_XFER` 两个屏障阶段，`:338-353`）
  **先对全部 sim unit 调 `work()`，再对全部调 `xfer()`**，
  `work()` 与 `xfer()` 之间隔着其它模块的 `work()`。因此外部实现里“在 `work()` 中发请求、在 `xfer()` 中收响应”的口径成立，
  但**不能**把两者当成同一时刻（同一周期内 xfer 看到的已是所有模块 work 之后的端口状态）。
  另外 `sim_main.cpp:25` 在 `argv[1]==0` 时把 `runTotalCycle` 改成 `-1`（无限跑，靠 `checkAllTaskFinish()` 退出）。
- 频率换算（仓库事实）：`core_wrapper::init()` 中 `ref_period_ = param_.soc_period_`、`self_period_ = param_.core_period_`
  （`core_wrapper.cpp:80-81`），来源 `TDavinciWrap.cpp:48`（`core_period_ = socCfg.m_aicClkPeriod`）与 `:50`（`soc_period_ = socCfg.m_socClkPeriod`），
  初值 200（`core_wrapper.h:44,74`）会被覆盖。完整推导链（仓库事实）：
  - `m_aicClkPeriod = 1.0 / m_aicFrequency`（`chi_common.cpp:1591`），`m_aicFrequency` 来自各 die 的 `TopologyAndIDMap.cfg:35`：
    TOP `aic_clk_frequency 1.5`、BOTTOM `1.4`、IO `2.4`（GHz）。AIC→Ring 的频率比同样按 die 不同：TOP/IO 为 `1`，BOTTOM 为 `1.0909`
    （`aic_to_ring_frequency_ratio`，TOP `:25`、BOTTOM `:25`、IO `:24`）。
  - `m_socClkPeriod` 在 `chi_common.cpp:1589` 的推导**已被注释**，实际由 `SoC.cpp:738` 从 `soc_param.m_socClkPeriod` 拷入，
    而 `soc_param.m_socClkPeriod` 由 `SoC_MD.cpp` 根据 `soc_md.cfg` 的 `main_clk_frequency 2.8` 推得（`soc_md.cfg:20` → `:917-920`），
    再在 `SoC_MD::create_die` 里分发给每个 die 的 `Soc` 构造（`SoC_MD.cpp:342`）；未配置时的默认值为 `1.0/1.0`（`SoC_MD.cpp:748`）。
    外部实现应直接读 `soc_md.cfg`，不要假定 `m_socFrequency=1`。
  - 故 TOP 本工程 AIC 周期 1/1.5、SoC 周期 1/2.8。`core_wrapper::work()` 的逻辑是（`core_wrapper.cpp:156-176`）：
    先 `ref_period_cnt_ += ref_period_`，随后 `while (self_period_work_cnt_ <= ref_period_cnt_) { adapter_->work(); core_->work(); self_period_work_cnt_ += self_period_; }`，
    退出时 `self_period_work_cnt_` 会**越过** `ref_period_cnt_` 一步。三个计数器都是**跨调用累积**的 `double`（`core_wrapper.h:75-77`，初值 0），
    `ref` 每次 +`soc_period`=1/2.8≈0.357，`self` 每次 +`core_period`=1/1.5≈0.667。因为两者同步累加，比值是 `soc_period/core_period`（≈0.536），
    所以**平均每个 SoC 周期只推进约 0.54 次 AIC 步进**（不是 1.87）；逐次调用为 1,1,0,1,0,1,0,1,… 的节奏（长程统计下几乎每次调用都是 0 或 1 次，极少出现 2 次）。
    外部实现必须照抄 `while (self <= ref) { …; self += period; }` 的累积语义，**不要**改成 `for (i < round(soc/aic))` 这类固定次数写法。
  - `xfer()` 与 `work()` **共用同一个 `ref_period_cnt_`**（`xfer` 不再自增 `ref`，`core_wrapper.cpp:178-195`），但使用独立的 `self_period_xfer_cnt_`，
    因此 `xfer()` 的平均步进频率与 `work()` 相同（≈0.54 次/SoC 周期）。外部实现必须复刻“每个调度周期先自增 ref，再按 self 累计、跨周期补偿”的规则，
    不能实现成“每 SoC 周期跑 N 次且丢弃余数”。两者共用 `ref` 且 `self` 增量和初值都相同，因此每一轮 `work`/`xfer` 的步进次数完全一致，只是分别驱动计算与访存两段。
- parsim 线程数（仓库事实，以 ESL 构建为准）：`parsim_` 由 `TDavinciWrap` 置 true（`TDavinciWrap.cpp:83`）→ `aic_param.parsim`（`core_wrapper.cpp:58`），
  同时 `aic_param.esl_env = true` 被**无条件**设置（`core_wrapper.cpp:61`）。首次建核时 `pem_aic_core` 若 `esl_env` 为真则走
  `tm_engine::tm_init_esl(num_ai_core)`，否则才走 `tm_init_parsim(parsim_thd_limit)`（`pem_aic_core.cc:36-50`）。
  因此本工程实际总走 ESL 分支：线程数 = `num_ai_core` = `total_num_core_` = `rankChipNum × aiDieNum × aiCorePortList.size() / 2`
  （`TDavinciWrap.cpp:41`、`core_wrapper.cpp:57`），`tm_init_esl` 直接 `sub_thd_num_ = thd_num`、`run_parallel_ = true`（`tm_sim.cc:1136-1146`）。
  **实测**：`LD_LIBRARY_PATH=$PWD/../lib ./sim 2` 输出 `[TmSim]: Run in parallel esl_sim mode, concurrency num is: 120`，
  `core0`/`core1` 被分配到线程 0/1（本仓库 12top×20 核 → 120）。
- parsim 模式：`esl_env=true` 使 `parsim_mode`/`pv_acc_mode` 的解析整段被跳过（`pem_aic_core_utils.cc:83` 的 `param.parsim && !param.esl_env`），
  `parsim_mode_` 保持成员初值 `TICK_SYNC`（`pem_aic_core_utils.h:131`）→ `work()` 走 `tm_work(thd_id)`，**FREE_RUN 分支在本工程不可达**。
  `aic_top_wrapper.h:47-48` 的 `parsim_thd_limit=0`、`parsim_mode=0` 仅在 `esl_env` 为 false 的其它构建方式下才有意义。
- 核↔线程映射：`TmSim::get_thd_id` 从顶层模块名 `core<N>.wrapper` 取数字后对 `sub_thd_num_` 取模（`tm_sim.cc:978-1005`）；
  `pem_aic_core::work/xfer` 只在 `core_id - initial_core_id == thd_id` 时推进（`pem_aic_core.cc:92-110`）。
  **风险**：若 `sub_thd_num_` 小于核数，不匹配的核在该线程上**完全不推进**（代码注释写“more than one core in the same thread”，但无补跑逻辑），
  表现为部分核 kernel 永不结束。外部实现替换调度层时必须保证“线程数 = 核数”，或自行实现一线程多核的轮询。
- 请求超时：`core_esl_inf::REQ_TIMEOUT_CNT = 50000`（`core_esl_inf.h:117`）用于 outstanding 超时打印。

## 4. 内部结构与关键处理流程

### 4.1 核内单元划分（仓库事实）

`davinci_model_v350_supercube/src/pem/unit/` 下：

| 单元 | 目录 | 职责 |
| --- | --- | --- |
| BIU | `biu/` | 对外总线请求、ROB/tag、读写仲裁（参数见 `[BIU]`） |
| MTE1/2/3 | `mte/` | L1↔L0A/L0B、GLOBAL↔L1、L0C↔GLOBAL 搬移（`[MTE]` 中 cubecore_ue_mte1/2/3 支持指令表） |
| Cube | `cube/` | 16×16×16 MAC 阵列：`cube_spec_npe=256`、`C0_K_size=32`、`FP32_FP16_mac_ratio=16`（`[CUBE]`） |
| Vector | `vec/`、`rvec/` | 向量运算、归约（`[VEC] su_vec_depth=4`） |
| SIMT | `simt/` | `max_warp_num=64`、`thread_num=32`、`issue_num=4`、`isa_version=11100`、`aic_dc_size=32`KB（TOML `:1677-1688`、`:753-760`） |
| Scalar/LSU | `sc/`、`seq/`、`ccu/` | 标量、LSU、指令队列/CCU |
| 存储 | `mem/` | L1/L0/UB/HSCB |

存储参数（`davidV200_cloud_config.toml`）：L1 512KB（8 bank、32bit bank 宽、4 写口/1 读口）、UB 384KB
（32 bank、8 bank group、port_num 13 类端口）、L0C 512KB（8 个 L0C、pingpong）。
两段容易混淆的 cache 配置要分开看：`[DCACHE]` 是 SIMT 数据 cache，`aic_dc_size=32`KB、64B line、4 way、128 set；
`[MVF]` 是 MTE/MVF 的数据 cache，`dc_cache_size=192`KB、128B line、4 way、128 set（`esl/TOP/top_Davinci/export_dv200_12top_2bot/etc/davidV200_cloud_config.toml:753-766`、`:1642-1670`）。

外部实现需要复刻的核内规模参数（`export_dv200_12top_2bot/etc/davidV200_cloud_config.toml`，只列有明确数值的项）：

| 子系统 | 关键参数（TOML 行） |
| --- | --- |
| 核结构 `[ARCH]` | `cube_core_num=1`、`vec_core_num=1`、`task_ostd_num=1`、`separate_arch=1`、`simt_flag_en=1`、`sub_core=["cubecore0","veccore0"]`（`:71-88`） |
| IFU `[IFU]` | `ibuf_size=16`、`fetch_size=16`、`dispatch_size=2`、`branch_pht_size=256`、`aic_ic_size=32KB`、4 way、128B line、`ic_prefetch_num=3`（`:580-600`） |
| BIU `[BIU]` | `bus_link_num=2`、`biu_num=2`、`biu_port_num=1`、`biu_port_width=64`、`brif_rob_depth=720`、`brif_ostd_64B=512`、`bwif_stb_depth=720`、`partial_type=2`（64+128 partial，开启后跨 128B 端口边界的小写会被**扩成 128B partial 请求**，`pem_bwif.cc:255-265,617-621`）、`standard_axi=0`（0=ict / 1=qiling；它只切换读命令仲裁器 `ict_rd_cmd_arbiter` / `axi_rd_cmd_arbiter`，`pem_biu.cc:386-391,1301`，不改变对外接口）、burst `[256,128,64]`（`:396-444`） |
| MTE 请求尺寸 `[MTE]` | 实际发出尺寸由 `[BIU] biu_rd_burst/biu_wr_burst` 决定（`pem_brif.cc:176`、`pem_bwif.cc:111`、`pem_mte_cbb.h:220-223`）；`[MTE] biu_rd_burst/biu_wr_burst=[512,256,128]`、`biu_big_burst=[4096,2048,1024,512,256,128,64]` 用于大块数据与大 burst 路径（`pem_mte_move_uegn.cc:67`、`pem_mte_cbb.h:225`） |
| OOO `[OOO]` | `idu_to_ooo_ostd=5`、`ooo_to_ldq/stq/shq_ostd=5`、`ooo_to_exq_ostd=2`（`:1554-1567`） |
| LSU `[LSU]` | `ldu_time_buf_depth=2`、`stu_time_buf_depth=6`、`max_blk_num=8`（`:1629-1641`） |
| 其它 | `[MVF]` `dc_cache_size=192KB`、128B line、4 way（`:1642-1666`）；`[L0A]/[L0B]`、`[SMASK]`、`[REG]/[IDU]/[ISU]/[SFU]/[TSU]` 各有独立参数段 |
| 编译期开关 `BIF_REV_LIMIT` | 由 CMake 选项 `bif_rev_limit` 生成 `-DBIF_REV_LIMIT`（`CMakeLists.txt:312-315`；`build_dv200_singleModule.csh:125,127` 对 **debug 与非 debug 都传**）。生效后：① 反向通路按 `pld->cbusy` 采样到 `rev_aic_win_vec_/rev_aiv_win_vec_`（`reverse_ostd_limit`，`pem_brif.cc:1618-1629`，仅在 `#ifdef BIF_REV_LIMIT` 内，`:1725-1729`）；② `exceed_ostd_rev_waterline` 用动态水线 `rev_ostd_waterline_[subcore]` 判断是否压住读请求（`:335-347`）；③ 水线本身由 cbusy 窗口更新：每 `[BIU] cbusy_update_win_num` 周期按窗口内最大 cbusy 取 4 档水线之一（`aic_chi_wrap` 之外，`esl/TOP/top_Davinci/export_dv200_12top_2bot/etc/davidV200_cloud_config.toml:460-467`），`cbusy_rd_ostd_most_en=1` 时按 `cbusy_ostd_most_step=[128,88,88,164]` 分步逼近（`pem_brif.cc:1678-1722`）。**注意**：水线数组本身在 `BIF_REV_LIMIT` 关闭时也会被解析（`pem_brif.cc:121-150`），所以 TOML 中 `cbusy_rd_ostd_waterline` 的个数必须恰好等于 `mte_port_num × 4`，否则两种构建都会 `PEM_ASSERT` |

注意：`[BIU] bus_link_num=2 / biu_num=2` 是**核内** MTE 总线通道数，与 SoC 级“每核 2 个 CA 端口（`portCntPerAic`）”
不是同一概念；外部实现不要混用这两个数（见 §2.3 拓扑条、§3.1）。

### 4.2 关键处理流程

1. **任务下发**：STARS/驱动写寄存器 → `core_wrapper::xfer()` 循环内 `core_esl_inf_->checkDispatch()` 置 `can_dispatch_=true`（`core_wrapper.cpp:179-197`）
   → 下一次 `work()` 循环内 `core_->set_ks_flag(true)`（`:170-173`）→ `pem_aic_core::kickstart()`。
   门控条件（仓库事实）：`ks_flag_en_` 来自 `aic_param.ks_flag_en = (sim_type_ == SIM_CA)`（`core_wrapper.cpp:59`）并传入 `aic_wrapper_ctx`
   （`pem_aic_core_utils.cc:67`）。`pem_aic_core::can_kickstart()` 在 `ks_flag_en_` 为 false 时直接返回 true，否则返回 `can_kickstart_`
   （由 `set_ks_flag(true)` 置位，`pem_aic_core.cc:150-162,482-485`）。**但 `pem_aic_core::kickstart()` 本身并不检查它**（`:163-172` 只检查 outstanding），
   而 STARS 侧对 `p_core->can_kickstart()` 的调用已被替换成 `if (true)`（`esl/MODEL/STARS_VENUS/src/stars_model/stars/stars_kickstart_ctrl.cpp:169-171`），
   所以 `ks_flag_en` 在本工程中只影响“谁能查询到就绪状态”，**不会阻断实际 kickstart**。真正限流的是
   `async_get_state_cnt(subcore_id) <= task_ostd_num_`（`pem_aic_core.cc:163-166`；本工程 `task_ostd_num=1`）。
   外部实现若要保留 CA 的“等 flag 再启动”语义，必须在 `kickstart()` 内部自行加门控，不能依赖现有模型。
2. **取指/执行**：SIMT IFU（L0 I-cache）+ Scalar 调度 → Cube/Vector/MTE 流水；数据缺失时经 BIU 发读请求。
3. **访存**：BIU 组装 `BIU_AICore_req_t` → `receiveReq` → `ChiWrapper` CHI REQ → Ring；
   读回经 `popRDat` 写回 L1/UB；写数据经 `receiveWrDat` → CHI DAT；响应经 `FinishReq` 回收 txn。
4. **block 结束**：`get_block_end/early_end` 上报；空闲时 `idle()` 遍历 sub-core 的 `thread_idle()`。
5. **同步**：核内以 `aic_sync_cb_(core_id, subcore_id, flag_mode, flag_id)` 通知 STARS（`esl/MODEL/Davinci/davinci_model_v350_supercube/src/pem/unit/ccu/pem_ccu.cc:3475`、`esl/MODEL/Davinci/davinci_model_v350_supercube/src/pem/unit/cube/pem_cube.cc:1202`），
   AIV 侧用 `aiv_sync_cb_`（`esl/MODEL/Davinci/davinci_model_v350_supercube/src/pem/unit/ccu/pem_ccu.cc:3480`），MTE 侧用 `mte_sync_cb_`（`esl/MODEL/Davinci/davinci_model_v350_supercube/src/pem/unit/mte/pem_mte_cmd_sch.cc:1611`）；回调由 `SoC::new_ai_top_die`
   绑定为 `StarsWrapper::aic_set_flag`（`esl/MODEL/SoC_MP_1982/src/SoC.cpp:113-115`）。WFE 回调绑到 `SoC::updateWfeStatus`（`esl/MODEL/SoC_MP_1982/src/SoC.cpp:111-112`），
   核侧 `TEslIntf::update_wfe_status` 再转发到该回调（`esl/MODEL/Davinci/src/TEslIntf.cpp:135-138`）。
- **WFE 现状**：核内 `PemCcu::exec_wfe` 只看本地事件寄存器 `event_reg_`（`wfe_bypas_en=false` 时 `event_reg_=false` 才停等），
  `SEVL` 置 `true`（`esl/MODEL/Davinci/davinci_model_v350_supercube/src/pem/unit/ccu/pem_ccu.cc:4213-4223,4468-4472`，`pem_ccu.h:160-166,514`）；
  而 STARS 方向的事件被**双重切断**：`TDavinciWrap::update_wfe_status` 的实现体被注释（`TDavinciWrap.cpp:129-132`），
  且 `core_esl_inf::gqm_proc` 不透传（§3.2）。本工程 `HSCB.wfe_bypas_en=false`（`davidV200_cloud_config.toml:819`），
  即 `WFE` 只能在核内 `SEVL` 之后继续。外部实现若需跨核唤醒，必须自己补通 `update_wfe_status → Pem::update_event_register`
  （`esl/MODEL/Davinci/davinci_model_v350_supercube/src/pem/arch/pem.cc:1733-1735`）。

### 4.3 异常与边界处理

- **端口/接口失效**：`core_esl_inf` 构造时置 `esl_inf_ = nullptr`、`attach()` 时赋值（`core_esl_inf.cpp:31,46`），各接口在空指针时返回安全默认值，
  外部实现应保留“未 attach 即拒绝”的语义，避免空指针访问。
- **unknown 地址读写**：`pem_aic_core::systemRead`（`esl/MODEL/Davinci/davinci_model_v350_supercube/src/model_wrapper/aic/pem_aic_core.cc:179-188`）对未识别的 SPR 地址打印错误并返回 `1`；
  对应 `systemWrite`（`:199-210`）同样打印错误、不写寄存器并返回 `1`，外部实现必须显式定义这种情况下的上报方式。
- **请求超时**：`REQ_TIMEOUT_CNT=50000` 周期统计无响应 outstanding（`esl/MODEL/Davinci/davinci_model_v350_supercube/src/model_wrapper/core_wrapper/core_esl_inf.h:117`、`core_esl_inf.cpp:119`），但该统计与
  “req_id not found” 报错都包在 `#ifdef ESL_REQ_PRINT_ENABLE` 内（`esl/MODEL/Davinci/davinci_model_v350_supercube/src/model_wrapper/core_wrapper/core_esl_inf.cpp:55,62`）；仓库构建脚本未定义该宏，
  即默认版本**不会**打印超时，外部实现不能依赖该日志做挂死检测，需自带 outstanding 检查。SMMU 侧另有 retry-many
  （`esl/TOP/top_Davinci/export_dv200_12top_2bot/parameter_AI_top/aic_chi_wrap.csv:239-243` 的 `SmmuRetryMany*` 阈值，属 SMMU/AA 包装行为，核侧无需实现）。
- **寄存器越界**：DAW 为每核映射 **16MB** 窗口（`esl/MODEL/Utility/TDaw.cpp:4433-4447`；窗口内容见 `esl/TOP/top_Davinci/export_dv200_12top_2bot/parameter_AI_top/daw.cfg:128-130`），
  不命中 `checkAicSprAddr` 的访问转 HHA PV 通路（`esl/MODEL/Davinci/src/TEslIntf.cpp:158-181`，`esl/MODEL/Davinci/include/CubeWrapper.h:58-59` 的 513G/1MB 常量只用于 `procDispatchReq` 拼物理地址）。
  命中但地址不在 35 项 SPR 表中时，`pem_aic_core::systemRead/Write` 都打印 `unknown address` 并返回 `1ULL`（`esl/MODEL/Davinci/davinci_model_v350_supercube/src/model_wrapper/aic/pem_aic_core.cc:179-210`），调用方不感知失败。
- **cbusy**：`esl/TOP/top_Davinci/export_dv200_12top_2bot/parameter_AI_top/aic_chi_wrap.csv:101-105` 中 `cbusyAicEn=false`、`cbusyFree/Light/Middle/Serious` 全为 1024，
  注意核内另有编译期 `BIF_REV_LIMIT` 通道（按 `[BIU] cbusy_rd_ostd_waterline` 限流），它与 CHI 包装侧的 `cbusyAicEn` **互不替代**；
  当前等价于不反压；`coefBpLv1/2/3`（`:41-43`）为 AA 侧系数，外部实现无需模拟。

### 4.4 配置与扩展性

- 核类型：`aicore_type V200` → `CORE_VERSION::ASCEND910V200ES`（`TDavinciWrap.cpp:67-70`）→ `davidV200_cloud_config.toml`（`ver_cfg.cpp:26`）。
- 容量/端口/深度均为 TOML 参数，可在不改代码的前提下调整；sub-core 列表见 `[ARCH] sub_core = ["cubecore0", "veccore0"]`（`esl/TOP/top_Davinci/export_dv200_12top_2bot/etc/davidV200_cloud_config.toml:85`）。
- CHI 包装参数（outstanding、buffer 深度、延迟、AA 配置）在 `aic_chi_wrap.csv`，外部实现应提供等价的可配置项。

## 5. 性能对齐方案

### 5.1 性能目标与关键指标

| 指标 | 定义/公式 | 依据 |
| --- | --- | --- |
| 核运算吞吐 | Cube：模型按 `iter = m_frac × k_frac × n_frac × cycle_ratio` 计周期，`cycle_ratio = 16×16/cube_spec_npe = 1`，即**每个 16×16×16 MMA 占 1 个周期（256 MAC/cycle）**；Vector 元素/cycle | `cube_spec_npe=256`、`m_frac_size=n_frac_size=16`、`m_para_frac=1`（`davidV200_cloud_config.toml:1191-1200`）；`pem_cube.cc:90-95,3624`；`pem_cube.h:279`；`aic_clk=1.5GHz`。注意 `C0_K_size=32` 只被 MTE 读取（`mte_pv.h:532`、`pem_mte_cbb.h:229`），Cube 侧按 `cube_size_=16` 分 K 片 |
| 访存带宽 | **读**：按数据块数 × 每块 flit 数计——`m_recvDataFlitCnt = ceil(size / m_miniDataSizeInByte) × ((m_miniDataSizeInByte+31)/32)`（`TChiCaReqTxn.cpp:828,841,871`），`m_miniDataSizeInByte` 取 `ai_flit_min_size = 64`（`TopologyAndIDMap.cfg:67` → `TChiWrapCfg.cpp:820`），即 **每 64B 数据出 2 个 flit**，512B cache line = 16 个 flit；**写**：`awAckEn` 为真（`deviceType=AIDevice` 强制，`TChiWrapCfg.cpp:818-823`）时按 `AxiWidthInBit=512` 计，512B = 8 个 flit（`TChiCaReqTxn.cpp:842-963`）。单 flit 载荷 `m_bitWidthOfFlitData/8 = 64B`（`Cube_bus_size=512`，`TChiWrapCfg.cpp:912-916`）。因此**读与写在同一字节数下的 flit 数与耗时口径不同**（读是写的 2 倍 flit），外部实现必须分别对齐。带宽 = flit 数 × flit 载荷 × `chi_wrap_frequency(1.5GHz)`，按每核 2 端口累加 | `esl/TOP/top_Davinci/export_dv200_12top_2bot/parameter_AI_top/aic_chi_wrap.csv:4,12,27,28`；`TChiWrapCfg.cpp:912-916,1072-1076`；`TChiCaReqTxn.cpp:69,828,842-963` |
| outstanding 并发 | CHI 包装 `readOutstanding=1024`、`writeOutstanding=1024`、`smmuOutstanding=1024`（`aic_chi_wrap.csv:30,33,34`）；核内 `task_ostd_num=1`（每核 1 个任务在飞）、BIU ROB 720、`brif_ostd_64B=512` | `esl/TOP/top_Davinci/export_dv200_12top_2bot/parameter_AI_top/aic_chi_wrap.csv`、`[ARCH]/[BIU]` |
| 延迟 | 前端取指 + 执行 + 访问延迟（L1/UB 延迟、SMMU 参数、AA 各级延迟） | TOML `[L1]`；`aic_chi_wrap.csv` 的 `m_AA2RingLatency=5`（`aic_chi_wrap.csv:211`）、`m_Ring2AALatency=2`（`:212`）、`m_AA2DeviceLatency=4`（`:213`）、`SmmuAwackDelay=1`（`:133`） |
| 资源占用 | L1 `total_size=524288`（512KB）、UB `total_size=393216`（384KB）、L0C `total_size=524288`（512KB）、SIMT DC `aic_dc_size=32`（KB）、MVF DC `dc_cache_size=192`（KB） | `davidV200_cloud_config.toml`：L1 `:1287-1290`、UB `:1313-1316`、L0C `:1275-1277`、SIMT DC `:753-759`、MVF DC `:1643-1646` |
| 端到端 | kernel 总 ticks、有效 MAC 利用率 | `core<id>_summary_log` 的 per-kernel 汇总只在 `subcore_end()` 写入（`esl/MODEL/Davinci/davinci_model_v350_supercube/src/common/pmu/pmu.cc:932-980`），短跑为空、完整 kernel 结束才有数据。`kernal total ticks`/`system total ticks` 另写于两处：`su_perf_summary()` 的 `log_ca/<core>.<subcore>_su_perf_summary_log`（`pmu.cc:1183-1212`，目录取 `dump_path`）与 `perf_pmu_log()` 的 `log_ca/0.<core>.<subcore>.perf_pmu.log`（`:1035-1055`，文件名带 `0.` 前缀，两者不同名）。两者都先过 `valid_veccore()`（`:1146-1176`），子核名不在 `LOG.perf_rveccores` 内直接返回（本工程 `["veccore0"]`，`davidV200_cloud_config.toml:28`），Cube 侧需先把 `cubecore0` 加入列表 |

### 5.2 对齐依据与对比对象

- **对齐依据**：`davidV200_cloud_config.toml` 与 `aic_chi_wrap.csv` 中的参数是模型侧“地面真值”；
  PMU 事件（`log_ca`）是行为基线。
- **构建口径**：`build_dv200_singleModule.csh` 会先 `source env_david_v200.csh`（`:5`），其中 `USE_SUPER_CUBE_ENV "true"`（`env_david_v200.csh:51`）
  才把 `coreModelName` 定为 `davinci_model_v350_supercube`（`build_dv200_singleModule.csh:42-46`）；变量缺失会退回 `davinci_model_v310`，
  `debug` 作为第 3 个参数时 `dbgOpt=debug`，否则默认 `release`（`:37-40`）。外部库应与现有产物同口径构建——`esl/MODEL/Davinci/davinci_model_v350_supercube/build/CMakeCache.txt`
  中记录的实际值为 `arch=v310`、`no_debug=on`、`bif_rev_limit=on`、`COREWRAP=on`、`ENVTOOL=on`（对应 `build_dv200_singleModule.csh:127`
  的 `opt nodebug envtool bif_rev_limit`）。其中 `arch` 只用于日志与选项记录（`CMakeLists.txt:244,374`），不影响产物；
  `bif_rev_limit` 改变 BRIF 限流行为（§4.1）。外部实现的性能比对必须注明是否开启该选项。
- **对比对象**：
  - 外部实现的 Cube/Vector 吞吐 vs `cube_spec_npe=256`、`C0_K_size=32`、`FP32_FP16_mac_ratio=16`（`esl/TOP/top_Davinci/export_dv200_12top_2bot/etc/davidV200_cloud_config.toml:1191-1200`）推导值。
  - 外部实现的任务启动/结束延迟 vs `kickstart` → `block_end` 的模型行为。
  - 外部实现的 PMU 事件 vs 模型 PMU 日志中同名事件（`CCU.scalar_*` 等）；文件是按 `LOG.perf_rveccores` 生成的
    （`log_ca/<core>.<subcore>_su_perf_summary_log` 与 `log_ca/0.<core>.<subcore>.perf_pmu.log`），默认只有 `veccore0`（见 §5.1、§5.3 第 3 条）。

### 5.3 验证方法

1. **接口冒烟**：以 `TEslIntfBase` 为替身，注入读/写/原子/部分写/flit 请求，检查 `txnId`、`globalId` 与响应回收。
2. **短仿真**：`cd esl/TOP/top_Davinci/export_dv200_12top_2bot && csh run.csh 0 run <threads> <cycles>`（需要 csh；本容器没有时见下方“若只想跑一次”）——`<threads>` 会经 `sed`
   写入 `soc_mp.cfg` 的 `esl_top_thread_cnt`（`run.csh:32-42`，当前值 32；不传 `<cycles>` 时默认 `runCycle=10`，`run.csh:29-32`），`<cycles>` 作为 `./sim` 参数（`run.csh:100`）。
   `esl_top_thread_cnt` 只决定 `SoC_MP::getThreadCnt()` 的返回值（`SoC_MP.cpp:268-271`、`:172-182`），**不影响** §3.4 的 `core_wrapper` 周期比，
   因此改线程数不会改变单个 AIC 的步进节奏；
   若只想跑一次且不改配置，直接用 `LD_LIBRARY_PATH=$PWD/../lib ./sim <cycles>`。
   确认打印 `whole system exit at cycles : <N>`（`sim_main.cpp:50`）。本机已用 `LD_LIBRARY_PATH=$PWD/../lib ./sim 50` 验证：输出 `whole system exit at cycles : 50`，
   并生成 `log_ca/core0.wrapper_log.dump`、`log_ca/core0_summary_log` 等（只有标题行，原因见下一条）；直接 `./sim 50` 会因找不到 `liblzma.so.0` 失败（该库在 `lib/` 下，`run.csh:10` 会设 `LD_LIBRARY_PATH`）。
3. **核日志**：`log_ca/core<id>.wrapper_log.dump`（启动参数/PC/共享内存）、`log_ca/core<id>_summary_log`（per-kernel 汇总）。
   注意 SU/PMU 明细的实际文件名与上述假设不同（仓库事实）：`su_perf_summary()` 只在子核名属于 `LOG.perf_rveccores` 时才写文件
   （`esl/MODEL/Davinci/davinci_model_v350_supercube/src/common/pmu/pmu.cc:1155-1182`；`summary_enable` 关闭时在 `:1182-1185` 直接返回），
   而本工程 `perf_rveccores = ["veccore0"]`（`davidV200_cloud_config.toml:28`），所以 Cube 侧不会生成 `cubecore0_su_perf_summary_log`——
   本机 `./sim 50` 实测 `log_ca/` 只有 `core*_summary_log` 与 `core*.wrapper_log.dump`，没有 `*_su_perf_summary_log`。
   `log_ca/core<id>_summary_log` 当前只有标题，是因为内容只在
   `PmuEngine::subcore_end()` 中写入（`esl/MODEL/Davinci/davinci_model_v350_supercube/src/common/pmu/pmu.cc:932-980`），而该函数只在 PEM 判定任务真正结束时调用
   （`esl/MODEL/Davinci/davinci_model_v350_supercube/src/pem/arch/pem.cc:1105,1141,1204`）；50 周期短跑没有 kernel 结束，所以文件为空。做端到端性能比对必须跑完整 kernel。
4. **计数比对**：与 Ring 侧、COC 侧交叉核对 AIC 端口流量。Ring 端口 xbar 每周期按通道/子通道统计 `chi_send_credit`，
   日志名为 `<xbar 名>_perf.txt` / `_debug.txt`（`esl/MODEL/Ring/src/TNetworkInterfaceXbar.cpp:591-593`），写入运行目录（多为 `log/<模块>Log/`，如 `log/3DioLog/`、`log/RingLog/`；`run.csh:88` 只负责建目录）；COC 的 `<prefix>_perf.txt` 由 `CoalesceBuf.cpp:341` 创建于 `log/CoalesceLog/`。三处文件名都随模块名变化，
   不要按固定文件名 grep，按 `*_perf.txt` 与端口号匹配。另注意 `log/` 是否被保留取决于日志级别与 `run.csh` 的清理分支；
   回归脚本只 `mv log`（`microBenchTest-v200.py:18`），不会重新生成文件。
5. **回归（case 级）**：`export_dv200_12top_2bot/microBenchTest-v200.py -CD <case_dir> -LD <log_dir> [debug]`（`-LD` 目录必须不存在，
   脚本 `assert` 后自建，`:229-232`；命令行未带 `debug` 时**不会**调用 `modifiy_aic_level()`（`main()` 在 `:215` 判断），`debug` 会把 `file_print_level/flush_level` 调到 2 并打开 `aicore_trace_enable`，`modifiy_aic_level()` `:60-75`）
   —— 它把 `case/<case_name>/sq_top.toml`（或 `op_top.toml`）写入
   `case/top.toml` 后调用 `./run.csh 0 run 16`，再把 `log/`、`log_ca/`、`log_top_die/` 归档到指定目录（`microBenchTest-v200.py:7-18`）。
   这是仓库中唯一真正驱动仿真的用例脚本，验收应以它为准。它遍历 `caseDir` 下的所有子目录（`:234-237`），所以 `case/top.toml`（文件）会被跳过，
   而 `case/` 下任何新增目录都会被当作用例执行，且每次运行都会覆盖 `case/top.toml`。
   **前置条件与陷阱**（已实测）：`run_sim()` 用 `os.system("./run.csh 0 run 16")` 启动，① 必须在能执行 csh 的环境里运行
   （`run.csh` 首行 `#! /bin/csh`；本容器无 `csh`，会打印 `sh: 1: ./run.csh: not found`）；② 即使 `run.csh` 根本没启动，脚本**仍返回 0**
   并照常 `mv log*` 到 `-LD` 目录，因此不能用退出码或日志目录是否生成判断成功，必须检查 `case/top.toml` 指向的用例是否真的打印过
   `whole system exit at cycles : <N>`；③ 无 csh 时可用 `LD_LIBRARY_PATH=$PWD/../lib ./sim <cycles>` 直接跑当前 `case/top.toml` 的用例。
   另注意 `esl/TOP/top_Davinci/basic_regression_test.sh` **不能**用作验收：它只 `cp`/`sed` 生成用例目录（`:6-11`），不运行仿真，
   且依赖仓库中不存在的 `export_1981_24C_DEBUG/`（`:11`），属于 1981 时代的脚本。
6. **基线 workload（已定，决策 #7）**：`mbtest_af01_nz_req256_stride512_tsize64512_rd903168_wr903168_loop1_atomic0`（`esl/TOP/top_Davinci/export_dv200_12top_2bot/case/` 下，
   `block_dim=120`、`group_dim=2`、`group_slice=60`、`schem=1`、`loop1`、`atomic0`；结构见 §7 末尾“参考 workload 结构”）。
   基线口径：**同一外部核库与当前 `libpem_davinci.so` 各跑一遍该用例**，比较 `log_ca/core<id>.<subcore>_su_perf_summary_log` 的
   `kernal total ticks` / `system total ticks`（`pmu.cc:1208-1212`）与 `log_ca/core<id>_summary_log` 的 per-kernel 汇总（§5.1）。
   该用例 120 个 block 并发在 120 核上跑（`block_dim=120`、`group_dim=2`/`group_slice=60`），每核一个 block，所以“kernel 结束”要以**全部核**的
   `get_block_end()` 归零、`core<id>_summary_log` 出现内容为准，不能拿单个核的日志代表整颗 kernel。
   注意 af01 是 Atomic=0 的 NZ 读写用例（`MMAD.f162f32` + `MOV_OUT_TO_L1_ALIGN_V2.b16` + `FIX_L0C_TO_OUT.f32`，`loop1`），
   既能覆盖 Cube 与 MTE 的 HBM 读写，也不含原子通路；原子语义（§3.2 待确认项）不在这个基线的覆盖范围内。
   注意仓库**没有**现成的基线文件，必须先自己产出：① 当前 `davidV200_cloud_config.toml` 的 `LOG.perf_event_log = false`（`:27`），
   `valid_veccore()` 第一行就返回 false（`pmu.cc:1146-1148`），不改就永远没有 `*_su_perf_summary_log` / `*.perf_pmu.log`；
   ② 把它改成 `true` 并把目标子核加进 `LOG.perf_rveccores`（当前 `["veccore0"]`，`:28`；`ARCH.sub_core = ["cubecore0","veccore0"]`，`:86`，
   顺序决定 `subcore_id`，Cube 是 0）；③ 本机 `./sim 50` 不生成这两类文件，工作树 `find` 为 0 个，`run_logs/` 的 21 个 `af01_*` 日志里也没有
   `kernal total ticks`，所以任何口头/PV 时代的 tick 数都不纳入对齐依据。
   跑法：先把 `case/top.toml` 的该行改成 `chip0.die0 ./case/mbtest_af01_nz_req256_stride512_tsize64512_rd903168_wr903168_loop1_atomic0/ sq_top.toml`（`microBenchTest-v200.py:5-15` 的写法），
   再在没有 csh 的环境里直接 `LD_LIBRARY_PATH=$PWD/../lib ./sim <cycles>`；跑完整 kernel 需要足够大的周期数，`sim N` 只推进 `N-1` 个周期（§8.4 第 2 条）。
   现有 `case/top.toml` 指向 `mbtest_d03_*`，但 top 里**没有 die 行**（第 2 行是空行；`stars_wrapper.cpp:140-166` 读不到匹配的
   `chip0.die0` 行就不会 `case_init`），直接 `./sim` 不会加载任何用例；跑基线前必须补这一行。

## 6. 实现风险、待确认问题与假设

### 风险

- **`TEslIntfBase` 版本选择**：构建实际使用的是 `esl/MODEL/Davinci/include/TEslIntfBase.h`，核模型侧 `common_inc/TEslIntfBase.h`
  是指向它的**符号链接**（`ls -l` 可直接看到，二者是同一文件）。同目录另有 `TEslIntfBase.orig.h` / `.new.h` / `.bif_rev_limit.h`
  三份历史变体，均未被构建脚本或源码包含；其中 `orig` 是旧接口（`FinishReq` 无 `reqChnlId`、`receiveReq/popRDat` 等无通道参数），
  `new` 仅参数名不同、签名兼容但不该使用；`bif_rev_limit` 变体则**是另一套 vtable**：`FinishReq(..., uint32_t reqChnlId)`
  多一个通道参数、`hasPopDat()` **无参数**，与已构建的 `libpem_davinci.so` 不兼容。任一份用在 `include/` 覆盖位置，都可能编译不过，
  或与已构建的 `libpem_davinci.so` 出现 vtable 槽位错配（同一槽位调用到不同签名）——这是最隐蔽的 ABI 风险，外部实现必须比对 md5 与 vtable 顺序，并对齐 `esl/MODEL/Davinci/include/TEslIntfBase.h` 的当前签名。
- **频率/调度**：`core_wrapper::work()`/`xfer()` 用跨调用累积的 `double` 计数器推进，AIC 与 SoC 周期比由 `m_aicClkPeriod/m_socClkPeriod` 决定
  （`core_wrapper.cpp:80-81`，初值 200 在 `core_wrapper.h:44,74`，由 `TDavinciWrap.cpp:48,50` 覆盖）；外部实现若改成固定 1:1 或“每周期固定次数”步进，
  会与 Ring/HA 的周期关系错位（TOP 实测比例 ≈0.54 次 AIC 步进/SoC 周期，见 §3.4）。
- **并行线程数**：ESL 构建固定 `tm_init_esl(num_ai_core)`，一核一线程（实测 120 核对应 `concurrency num is: 120`）；
  `pem_aic_core` 只在 `core_id - initial_core_id == thd_id` 时推进（`pem_aic_core.cc:92-110`），线程数一旦小于核数，
  不匹配的核不会被调度而挂死（无补跑逻辑）。外部实现替换调度层必须保证线程数 **等于** 核数（ESL 构建即如此）。
- **寄存器地图不全**：模型只注入 `aic_wrapper_ctx::init_spr_map()` 的 35 个 SPR 地址（`pem_aic_core_utils.cc:496-533`），
  任务 kickstart/结束的完整寄存器表不在仓库，外部实现若自造地址会与 STARS 下发不匹配。
- **SMMU**：核侧 `BIUSmmuMasterID/Flag` 透传语义需与 SMMU IP 一致，否则地址翻译失败。
- **cbusy/backpressure**：当前 `cbusyAicEn=false` 且各级 cbusy 阈值均为 1024（`esl/TOP/top_Davinci/export_dv200_12top_2bot/parameter_AI_top/aic_chi_wrap.csv:101-105`），等价于不反压；
  若后续开启 cbusy 而外部实现不按 AA 阈值回传 cbusy，带宽/延迟会与模型不一致。

### 待确认

下面这些条目在旧稿里是“待答复”，现在 #1–#5、#7 已有结论（决策表），只有标 **待确认** 且不影响落地路径的项仍需资料；每一项都指向具体章节：

- 实现粒度（整核 / 仅 PEM 核 / RTL 适配 / 直连 CHI）→ 见决策 #1。
- 是否支持 BOTTOM die 的 AIC → 见决策 #3。
- 寄存器完整性：35 项 SPR 之外的启动/结束寄存器需 ISA 手册 → 见决策 #4、输入清单。
- `0x5140 ONLY_COREID` 的初始化来源：模型只写 `COREID`、不写 `ONLY_COREID`（§3.3），STARS 是否依赖它需确认。
- 性能基线 workload 已定为 `mbtest_af01_nz_req256_stride512_tsize64512_rd903168_wr903168_loop1_atomic0`（决策 #7）；目标数值仍由决策 #2 的“对齐 ESL 参数 + PMU 日志回归”定义，尚无绝对阈值。
- 原子 load 的实际语义：模型中 `m_isAtomicLoad`（`AxiReq` 字段）与 `type`（`m_atomicType`）两套标记并存，
  `TChiCaReqTxn` 只断言 `m_isAtomicLoad ⇒ !m_isRd`（§3.2）。外部实现应选择“只信 `m_isAtomicLoad`”还是“只信 `type∈{2..7}`”，需与 STARS/BIU 的现状对齐。
- d03 目录里的 `test_aic_access_v310_self.{S,cce,bin}` 是否与 `isa_version=11100` 一致 → 与决策 #4 同一问题（基线 af01 的 `test_double_buffer_nz_self.bin` 反汇编头是 `test_double_buffer_nz.o: file format elf64-hiipu`，目录里同样没有版本标记，未验证 ISA 版本）。
- 用例铺满 120 核（`block_dim=120`）与外部实现核数是否一致：基线 af01 已确认 `block_dim=120`、120 核并发（§7 基线 workload 结构），
  若外部实现少于 120 核需改用例（`SM_BATCH` 下 block 数超过空闲核数就不下发，`stars_block_scheduler.cpp:226-247`）。
- **`soc_md_unions.cfg` 内容未知**：`soc_mp.cfg` 的 `chip_type {1,0}` 使 `type1` 的两个 chip-die 走 `SoC_MD.cpp:146-153` 的
  `read_configure_file("./soc_md_unions.cfg")` 分支，但该文件不在仓库里（`find` 为 0 个）。实测 14 个 die、120 核说明它实际存在且决定了
  TOP die 数量；外部实现若需要精确的 `davinciId ↔ die ↔ 端口` 映射，必须取得这份文件。

### 决策项（7 项结论 + 展开取值、替代方案与影响面）

| # | 决策项 | 结论（状态） | 本稿展开取值 | 替代方案 | 选择后需要改动的章节 | 缺信息时的后果 |
| --- | --- | --- | --- | --- | --- | --- |
| 1 | 实现粒度 | 已定（用户确认：整核替换 `libCuberWrapper.so`） | 整核替换 `libCuberWrapper.so`（§2.4 第 1 行），对外仍是 `TDavinciWrap` | 只换 `libpem_davinci.so`（保留现有包装与 `TEslIntf`）/ RTL 经 AXI 适配进 `TEslIntf` / 直接接 CHI | §2.3、§2.4、§3.2、§4 | 若外部核只提供函数级 API，则只能做功能验证，§5 的周期指标无法成立 |
| 2 | 性能对齐目标 | 已定（用户确认：对齐现有 ESL 参数 + PMU 日志回归） | 对齐现有 ESL 参数（TOML + `aic_chi_wrap.csv`）并用 PMU 日志做回归比对 | 对齐芯片规格书（需提供数值表）/ 只保证功能等价 | §5.1、§5.2 | 没有目标数值时只能做“参数一致”而非“性能一致” |
| 3 | 拓扑范围 | 已定（用户确认：只有 AIC 的 AI die，不含 BOTTOM） | 只做 TOP die 20 核（`ai_core_port_list` 20 个端口 `0x0..0x13`，`port_cnt_per_aic=2`，`ai_core_ca_en=true`；`TopologyAndIDMap.cfg:85`） | 另含 BOTTOM die（每端口 1 核，需同时改 `ai_core_ca_en=true` 并补 `ai_core_port_list`） | §2.3 拓扑条、§3.1 | BOTTOM 若启用而外部实现按 2 端口建核，会出现端口数不匹配 |
| 4 | 寄存器与 ISA | 已定（用户确认：35 项 SPR + `isa_version=11100`） | 沿用模型 SPR 子集 + `isa_version=11100` | 按 ISA 手册完整实现（需手册） | §3.3、§4.2 任务下发 | 自造地址与 STARS 下发不一致，kernel 无法启动 |
| 5 | 并行调度 | 已定（用户确认：一核一线程、`tm_init_esl(num_ai_core)`、`TICK_SYNC`） | ESL 构建下固定：`tm_init_esl(num_ai_core)`、一核一线程、`parsim_mode_` 初值 `TICK_SYNC`（实测 120 核/120 线程） | 非 ESL 构建的 `tm_init_parsim(parsim_thd_limit)`（`parsim_thd_limit=0` 取全部核数）；`FREE_RUN` 在本工程不可达 | §3.4 parsim 段、§5.3 | 线程数<核数时部分核不推进，表现为挂死；改成 FREE_RUN 需同时改 `esl_env`，会影响 PV 加速语义 |
| 6 | RTL 的 BIU 协议（仅方案 1 的 RTL 分支需要） | 跳过（第 1 项 = A，不走 RTL 适配；保留默认值仅作参数口径） | 按当前模型口径：CHI 侧数据宽度 512bit（`AxiWidthInBit=512`、`Cube_bus_size=512`），核内 BIU 为 ICT 风格（`[BIU] standard_axi=0`、`biu_port_width=64`），经适配层映射到 `BIU_AICore_req_t` | 直接输出 CHI flit（需自行实现属性/ID 映射）/ RTL 原生 AXI4 | §2.3 第 2 条、§3.2 | 若 RTL 是标准 AXI4 而适配层按 ICT 语义（如 RD/WR 分通道、partial 规则）转换，会出现属性或 burst 尺寸不一致 |
| 7 | 性能基线 workload | 已定（用户确认：基线 workload = `mbtest_af01_nz_req256_stride512_tsize64512_rd903168_wr903168_loop1_atomic0`） | 在 `case/mbtest_af01_nz_req256_stride512_tsize64512_rd903168_wr903168_loop1_atomic0/` 上跑完整 kernel，取 `log_ca/core<id>.<subcore>_su_perf_summary_log`（`perf_event_log=true` 且子核在 `LOG.perf_rveccores` 内）与 `log_ca/core<id>_summary_log` 作为基线（§5.3 第 6 条） | 改用 `mbtest_d03_req128_stride4096_rd1835008_wr0_loop1_atomic0` / 追加其它用例组成回归集 | §5.3 第 6 条、§7 参考 workload 结构、§8.4 第 5 条 | 不改 `LOG.perf_event_log`/`perf_rveccores` 就没有 PMU 文件；`case/top.toml` 缺 `chip0.die0` 行则根本不会加载用例 |

### 讨论方式（建议按编号回复）

7 项决策已全部收敛（上表“结论（状态）”列），正文其余章节均按这些结论展开，与旧稿的“默认取值”不一致处以上表为准。
若日后需要改变某一前提，仍可按编号回复，例如：

```
1=B（仅换 libpem_davinci.so）
2=A（对齐 ESL 参数）
3=A（TOP only）
4=B（按 ISA 手册，手册见 <路径>）
5=A（保持一核一线程）
6=（走 RTL 时）AXI4 / 512bit
7=<workload 名称或回归集路径>
```

表中“跳过的项”不再影响落地路径；第 6 项的取值只保留为“若走 RTL 适配时的参数口径”。

### 外部实现自检清单

外部团队在提交可替换库之前，按下列顺序自检；每项都是仓库内可执行的检查：

1. **符号契约**：`nm -DC --defined-only <lib>` 覆盖 §2.4 表中该类替换点要求的符号集，且没有同时对 `libCuberWrapper.so`/`libpem_davinci.so`
   重复定义同一符号（避免链接顺序决定行为）。
2. **构建开关**：以 `PEM_MODEL=1` 编译（`esl/MODEL/build_dv200_singleModule.csh:109-127`），否则会走到 `TDavinciCfg`/`CubeWrapper.h:7`
   的非 PEM 分支，接口对不上。
3. **端口与 ID**：每核 CA 端口数等于 `portCntPerAic`；`m_chipMasterNum` 公式不变（§3.2）；`txnId/globalId` 生成与 `TEslIntf.cpp:311-313` 一致。
4. **时序比**：`core_period_/soc_period_` 的步进比例与 `core_wrapper.cpp:80-81,156-176` 相同；parsim 线程映射与 §3.4 一致。
5. **短仿真**：替换库后重新 `LD_LIBRARY_PATH=$PWD/../lib ./sim 50`（或 `csh run.csh 0 run`），确认打印 `whole system exit at cycles : 50`，
   且 `log_ca/core0_summary_log`、`log_ca/core0.wrapper_log.dump` 正常生成（`*_su_perf_summary_log` 默认不生成，见 §5.3 第 3 条；超时日志默认编译关闭，见 §4.3，不能作为判断依据）。
6. **寄存器通路**：经 DAW（`Cube_DAW_entry`，核 0 窗口 `0x1d8000000..0x1d80ffffff`）读 `0x5118 COREID`，与 §3.3 的全局子核编号公式比对；
   写 `0x80 PC` 后回读同一地址。注意经 `pvRead/pvWrite`、`SoC::aic_spr_*` 两条路径时会先 `& 0x3fffff`，只能覆盖核内偏移 `0..3fffff` 的 SPR；
   `0x20000000 PREV_TASK_DONE` 在这两条路径上不可达（§3.3）。同时检查每核 16MB 窗口内的子核偏移 `0x10000` 解码。

### 外部实现所需的输入清单（交接项）

以下资料不在仓库中、或只在仓库中部分存在，外部团队开始实现前需明确由谁提供：

| 资料 | 仓库现状 | 外部实现用途 |
| --- | --- | --- |
| ISA 手册（含 `isa_version=11100` 指令编码/延迟） | 仅有 `isa_version` 配置值；仓库另有 V310 参考 Excel（见 `esl/MODEL/Davinci/davinci_model_v350_supercube/bin/`，文件清单见下文“参考文档”） | 取指/译码/执行流水与 §5 吞吐 |
| 启动/结束/异常寄存器完整定义 | 仅 `init_spr_map()` 的 35 个 SPR 地址 | §3.3 任务下发与 block 结束上报 |
| SMMU 配置（页表格式、MasterID 分配） | 只有 `BIUSmmuMasterID/Flag` 透传字段 | 访存地址翻译 |
| STARS flag / HSCB 消息格式 | 只有回调签名（`SoC.cpp:112-119`） | 任务调度与跨核同步 |
| 性能规格书与目标 workload | 无 | §5 的数值目标 |

### 参考文档（仓库内已有，版本需核对）

| 文件 | 内容 | 与本文的关系 |
| --- | --- | --- |
| `esl/MODEL/Davinci/davinci_model_v350_supercube/bin/DaVinci AIC V310 ISA Encoding for Vector Thread SIMT Extension.xlsx` | 4 个 sheet：`Main SU Encoding`（84 行）、`SIMT`（119 行）、`SIMT_for latex`、`SIMT.old`；列含 `Instr`、`[31]..[0]` 位段、`STALL CYC` 等，指令示例 `LD/LDG/LDS/LDK/ST/STG/STS/MOV/BRANCH/FMAD/NOP` | 可作 Scalar/SU 指令编码与 stall 周期的参考；**文件名为 V310、表内无版本号**，是否等同 `isa_version=11100`（V200）**待确认** |
| `esl/MODEL/Davinci/davinci_model_v350_supercube/bin/Ascend AIC V310 EXCP DS David.xlsx` | 9 个 sheet：`EXCP`（179 行）、`OLD`、`WARN`、`err mask summary` 等 | 异常分类与错误掩码参考（§4.3 错误寄存器 `AIC_ERROR_0..5` 的语义来源） |
| `esl/MODEL/Davinci/davinci_model_v350_supercube/bin/DaVinci AI CORE V310 AIC_ERROR 配置错误表.xlsm` | 错误码配置表 | 同上，用于异常上报对齐 |
| `esl/MODEL/Davinci/davinci_model_v350_supercube/bin/ca_pv_comp.py` | `--help` 为 “Compare CA/PV address coverage, or parse CA only with --ca_only”；参数 `cfg`（如 `./bin/addr_log`）+ `mode` 取 `wr` 或 `rd` | 比对 CA/PV 的读写地址覆盖，可用于外部实现与参考模型的访存覆盖核对（§5.3） |

### 落地步骤（外部实现建议）

按“先隔离验证、再替换装配”的顺序推进，每一步都以仓库内可执行结果为验收：

| 阶段 | 动作 | 验收证据 | 风险点 |
| --- | --- | --- | --- |
| 0. 模型目录装入 | 把外部核模型目录准备好后，在 `esl/MODEL/Davinci/` 下执行 `python3 replace_v200.py <new_model_path>`（`replace_v200.py:189-196`）：它把现有 `davinci_model_v350_supercube` 改名为 `davinci_model_v350_supercube-old` 并 `cp -r` 新目录（`replace_v200.py:42-47`），再改写新目录 `etc/davidV200_cloud_config.toml` 的 `core_enable_mask/file_print_level/screen_print_level/flush_level/aicore_trace_enable/dpm_trace_enable/rd_bdwt_limit_*/cbusy_*`（`replace_v200.py:137-187`），`CMakeLists.txt` 里 `/usr/bin/gcc`、`/usr/bin/g++` 两条绝对路径改成 PATH 版本（`replace_v200.py:68-81`），并删除 `.git`、`tests`（`replace_v200.py:83-88`）；同目录另有一份 `replace_aicore.py` 对应 1981 时代的 `davinci_model_v310` + `1982_cloud_config.toml`/`1982_cloud_v130_config.toml`（`replace_aicore.py:123-137`），**不要**用于本工程 | 新目录里 `src/common_inc/{TEslIntfBase.h,chi_common.h}` 仍是**符号链接**（指向 `esl/MODEL/Davinci/include/TEslIntfBase.h` 与 `esl/MODEL/chi_interface/include/chi_common.h`），随 `cp -r` 拷过来仍有效；`git status` 应只在 `davinci_model_v350_supercube/` 下出现改动 | 这是**整目录替换**，不是编译入口：改完还要走阶段 3 的 `build_dv200_singleModule.csh Davinci` 才会产出 `build/lib`；它改写的 `file_print_level=6` 等是“日志关闭”级别，若外部模型不消费这些键，`write_params_file()` 找不到键会直接 `raise ValueError`（`replace_v200.py:36`）；`bin/cmake_so.sh` 接受的版本名只有 `1951pg1`、`1951pg2`、`cloud`、`v300`、`v310` 五个（`bin/cmake_so.sh:31-33,95-140`），本工程 V200 直接用 `build_dv200_singleModule.csh` 即可，不要照抄其中的版本参数 |
| 1. 接口对齐 | 以 `esl/MODEL/Davinci/include/TEslIntfBase.h` 为准实现接口类；用 §2.4 的 `nm -DC --defined-only` 比对符号 | 符号集完全覆盖且无重复定义 | 误用 `common_inc/TEslIntfBase.orig.h` 等历史变体 |
| 2. 事务级单测 | 在 `TEslIntfBase` 替身上注入读/写/原子/partial/flit 请求，校验 `txnId`、`globalId`、`m_reqType` | 与 `TEslIntf.cpp:269-390` 的字段映射逐项一致 | §3.2 中“不读取”的字段被误当作有效输入 |
| 3. 独立构建 | `cd esl/MODEL && csh build_dv200_singleModule.csh Davinci`（内部以 `PEM_MODEL=1` 编译，并会覆盖 `common_inc/chi_common.h`、`TEslIntfBase.h`，`:109-113`）产出 `davinci_model_v350_supercube/build/lib/*.so`；脚本自身会 source `env_david_v200.csh`（`:5`）与 `env-make.csh`（`:6`），因此不必手动 export 那些 `USE_*` 变量 | 构建成功、`nm` 符号正确 | 未定义 `PEM_MODEL` 会走 `CubeWrapper.h:7` 的非 PEM 分支；缺少 csh 时无法执行该脚本 |
| 4. 隔离冒烟 | 把产物放进 `$MODULE_IP_PATH/Davinci/davinci_model_v350_supercube/build/lib/`，再在 `export_dv200_12top_2bot` 下 `LD_LIBRARY_PATH=$PWD/../lib ./sim 50` | 打印 `whole system exit at cycles : 50`，`log_ca/core0.*` 正常生成 | 直接改 `../lib` 会被 `copy_lib.csh:15-16` 的 `rm -rf` 冲掉 |
| 5. 装回工程 | `csh run.csh 0 make` 由 `copy_lib.csh:35-38` 重新拷贝 `Davinci` 产物 | 同上，且 `../lib/libCuberWrapper.so` 为外部版本（`md5sum` 比对） | 顶层 `Makefile` 不重建 `Davinci`，需先完成阶段 3 |
| 6. 性能比对 | 按 §5.1 指标在 `mbtest_af01_nz_req256_stride512_tsize64512_rd903168_wr903168_loop1_atomic0` 上对比 PMU 日志（改 `LOG.perf_event_log=true` 并把目标子核加入 `LOG.perf_rveccores`，§5.3 第 6 条） | 指标差值在约定阈值内（阈值由决策 #2 的“对齐 ESL 参数 + PMU 回归”确定，尚无绝对数值） | 不改 `perf_event_log` 则永远没有 PMU 文件；`case/top.toml` 缺 `chip0.die0` 行则不会加载用例 |
| 7. 回归 | `export_dv200_12top_2bot/microBenchTest-v200.py -CD <case_dir> -LD <log_dir> [debug]`（遍历 `case_dir` 下每个子目录，内部执行 `run.csh 0 run 16`） | 每个 case 打印 `whole system exit at cycles : <N>`，`log_ca/core*_summary_log` 有 per-kernel 汇总 | 现有 case 只有 `mbtest_af01…`、`mbtest_d03…` 两个；`basic_regression_test.sh` 不跑仿真、不可用作验收 |

安装位置说明（仓库事实）：`copy_lib.csh` 位于 `esl/TOP/top_Davinci/export_dv200_12top_2bot/copy_lib.csh`（由同目录 `run.csh` 的 `make` 分支 `source copy_lib.csh` 调用，
`run.csh` 自身 `:4` source `../env/env-make.csh`），每次 `make` 都会先 `rm -rf ../lib` 再 `mkdir` 重建（`copy_lib.csh:15-17`），
`Davinci` 模块的 `.so` 固定取自 `$MODULE_IP_PATH/Davinci/davinci_model_v350_supercube/build/lib/*.so`（`copy_lib.csh:34-38`），
其中 `USER_PROJ_DIR=$ROOT`、`MODULE_IP_PATH=$ROOT/MODEL`，而 `ROOT` 是把当前路径 `/esl/` 之后的部分截掉再补回 `/esl/` 得到的仓库 `esl/` 绝对路径，即只要在 `esl/` 下执行，`copy_lib.csh` 的源目录都指向 `esl/MODEL/Davinci/davinci_model_v350_supercube/build/lib`（仓库根下相对路径；脚本里是 `$ROOT/MODEL/...`，`env-make.csh:2-15`）。
因此外部实现的**唯一持久安装点**是该 `build/lib` 目录，而不是 `export_*/lib`；直接改 `export_*/lib` 会在下次 `make` 时被删掉。

补充（仓库事实）：顶层 `Makefile` 在 `USE_SUPER_CUBE` 未定义时把 `CORE_PATH` 指向 `davinci_model_v310`（`esl/TOP/top_Davinci/export_dv200_12top_2bot/Makefile:69-73`）；`run.csh` 已把 `USE_SUPER_CUBE=` 传给 `make`（`run.csh:4` 固定 `set USE_SUPER_CUBE = 1`，`:55-57`），因此**不要**自己手写不带该变量的 `make`，否则会选到 `davinci_model_v310` 目录（`esl/TOP/top_Davinci/build_david_v200.csh:8` 只 source
`env/env-make.csh`，不设 `USE_SUPER_CUBE`，但它本身只调 `compile_parallel_david_v200.csh`，后者会 source `esl/MODEL/env_david_v200.csh:51` 设 `USE_SUPER_CUBE_ENV=true`，而 `build_dv200_singleModule.csh:42-46` 据此选 `davinci_model_v350_supercube`）——`run.csh make` 本身不重新编译 `Davinci` 模块，只做拷库 + 顶层链接。

### 假设

- 外部实现保持 `TEslIntfBase` 语义（含 `BIU_AICore_req_t` 全部字段）与 CHI 四通道 credit 流控。
- 只实现有 AIC 的 AI die（本工程实测 120 个核，见 §2.2 核心编号条），不在 IO die 上建核；每个 TOP 风格 die 的端口数为 20（`0x0..0x13`）。
- 沿用 `davidV200_cloud_config.toml` 与 `aic_chi_wrap.csv` 参数。
- 与 STARS 的同步 flag、HSCB 消息沿用现有回调签名。
- 7 项决策已全部确定（§6 决策表“结论（状态）”列），本文其余章节按该表展开；若日后改选，只需替换对应章节，不改变整体结构。

## 8. 外部实现落地骨架（建议）

以下骨架以决策 #1 的默认值（整核替换 `libCuberWrapper.so`）为背景，给出“类长什么样、每周期做什么、失败怎么暴露”。
代码只是接口示意（非仓库代码），真实签名以 `esl/MODEL/Davinci/include/TDavinciWrap.h`、`TEslIntfBase.h`、
`esl/MODEL/Davinci/davinci_model_v350_supercube/src/common_inc/aic_top_wrapper.h` 为准。

### 8.1 类结构

```
class ExtAicWrap : public chi_interface::ChiModule          // SoC 只认 work_phase()/xfer_phase()
{
public:
    ExtAicWrap(name, davinciId, std::vector<uint32_t> ports,
               chi_interface::TSocCfg& cfg, soc_platform::SoC* soc);
    void attach();                                          // 建 ExtEslIntf 并绑定 ChiWrapper/SMMU/AA、STARS/HSCB/WFE 回调
    void build();                                           // 实例化 CHI 端口（每端口 1 个 CHIPort）与核本体
    chi_interface::CHIPort* getChiPort(uint32_t portId);    // 与 §3.1 的端口表一致
    void work_phase();                                      // 见 8.2
    void xfer_phase();                                      // 见 8.2
    aic_top_wrapper* getAicPtr();                           // 必须是 aic_top_wrapper 唯一基类（§2.4）
    // LoopBack getter/setter、attach_{wfe,sync,hscb}_cb、reset 等按表补齐
private:
    ExtEslIntf*             m_pExtEslIntf;                  // 实现 TEslIntfBase 全虚函数
    ExtCoreBody*            m_pBody;                        // 取指/Cube/Vector/SIMT/MTE/BIU
    std::vector<chi_interface::CHIPort*> m_ports;           // 与 m_caPortIdList 一一对应
    ChiWrapper*             m_pChiWrapper;                  // 必须保留（SoC.cpp:128-131 直接解引用，§2.4）
};
```

两条硬约束：`m_pChiWrapper`、`m_pEslIntf`（`esl/MODEL/Davinci/include/TDavinciWrap.h:40-48` 的成员顺序）不得改动；
`getAicPtr()` 返回的对象必须在首地址处就是 `aic_top_wrapper`（`pem_aic_core.h:23` 的单继承前提）。

### 8.2 每周期动作

| 阶段 | 外部实现要做什么 | 对应仓库语义 |
| --- | --- | --- |
| `work_phase()` | 先推进 CHI 包装（`ChiWrapper::work()`），再按 §3.4 的累积步进跑核本体：SMMU 包装延迟、取指/执行、BIU 组装请求 | `TDavinciWrap.cpp:168-174` |
| 步进 | `ref += soc_period`；`while (self <= ref) { body->work(); self += core_period; }`，`ref` 在 work/xfer 间共享（本工程约 0.54 次/股，§3.4） | `core_wrapper.cpp:156-176`（work）、`:179-197`（xfer） |
| 发请求 | `canReceiveRdReq/WrReq` 通过后 `receiveReq()`；写请求再 `canRecvAiWrDat → receiveWrDat(txn)`；每请求记 `txnId` | `pem_adapter.cc:600-648,650-690` |
| 请求走哪条线 | `receiveAIReq(req, chnl)` 按 `m_isRd` 选读/写请求队列，`chnl` 同时被写入 `m_aicRdReqChnlId`（写请求也会填），读数据/写数据按同一 `chnl` 回收（`TEslIntf.cpp:313-352`） | §3.2；端口 0/1 必须成对使用 |
| `xfer_phase()` | 收数据：`hasPopDat(id) → popRDat(...)`；收 DBID：`sendAiDbid`（判 `-1`）；收响应：`FinishReq(..., channel)` | `pem_adapter.cc:200-221,425-460,512-536` |
| 结束上报 | `get_block_end(subcore)`/`get_block_early_end(subcore)` 返回**剩余未确认的结束事件数**并自减（`pem_aic_core_utils.cc:445-470`，`block_end` 还要顺带 pop 一个 `state_`、触发 `get_block_end_pmu`）；STARS 每周期把它当真值轮询（`stars_wrapper.cpp:516-539`，`sub_idx=0` 报 AIC、`>0` 报 AIV），所以一次 block 结束只能“投递一次” | `aic_top_wrapper.h:77-78` |
| 空闲 | `SoC_MP` 通过 `checkAllTaskFinish()` 判定全任务结束，判据是 `SoC::m_isSocSubFinish`（`SoC_MP.cpp:184-210`、`SoC.cpp:1746-1812`），后者要求 TS 流、STARS 任务、CCUM、Linx 全部完成 | `sim_main.cpp:27-47`；外部核不直接写这个标志 |

`work()` 与 `xfer()` 之间隔着其它模块的 `work()`（`TUniSchd.cpp:298-353`），**不能**假设“本周期发的请求本周期就能在 xfer 里收到”。
同一次 `work()` 内的 re-entry 之间同理，以 `can*` 握手做门控，而不是“下个 tick 就能发”。

### 8.3 错误处理与可观测性

- 越界/空队列是 `assert` 而非返回码：`popRDat`（`ChiWrapper.cpp:1966`）、`pushWrDat`、`decrease_credit`、`ChnlId` 越界、`type` 非法（`TEslIntf.cpp:353-355`）。
  外部实现应在自己层内先检查并打印带 core/txn/addr 的错误，再决定 terminate（与模型一致）或返回错误码（需改 `SoC` 侧契约）。
- 超时：模型默认 **不** 打印（`ESL_REQ_PRINT_ENABLE` 未定义，`core_esl_inf.cpp:44-46,55-62`），外部实现必须自带 outstanding 计数与超时打印。
- 日志：`log_ca/core<id>.wrapper_log.dump` 记录配置/版本（§2.3 版本门禁，`core_wrapper.cpp:291-296`，实测 5 行）：
  `Core 0 (CA) init with config file: <绝对路径>`、`SRC_RELEASE_TAG: 8b45f7e593 l00951103`、`CFG_RELEASE_TAG: DavidV200_tag_BetaIsa14.2.0_20261019`
  等；`core<id>_summary_log` 只在正常结束写；进程退出前调用 `dirSaveDump()` 保证 CHI/AA 侧 dump 落地（`TEslIntf.cpp:502-505`）。
  外部实现要保留这两个文件的**同名同路径**，否则下游脚本按名取日志会静默拿不到。
- 排障日志：`core<id>.wrapper_log.dump` 只有约 5 行、**不含逐请求信息**。逐请求日志在适配层：`ADPT_CLOG_DEBUG`（`pem_adapter.cc:38-41`）
  写进 `log_para_t(log_name)` 创建的 spdlog 文件（`pem_adapter.cc:111-120`，文件名 `<log_name>_core<idx>.dump`、目录 `global_log_cfg_t::path`），
  记录 `receiveReq/popRDat/FinishReq` 的 addr、size、axiId、channel，级别取 `WRAPPER.adapter_log_file_level`（本工程 `6`，`:113`）。
  核内日志级别是 `WRAPPER.aic_wrap_log_file_level`（`2`，`:112`），全局 `LOG.file_print_level`（`6`，`:21`），目录可整体由 `CAMODEL_LOG_PATH` 改（`pem_log.cc:242-243`）。
  外部实现如果只写 `wrapper_log.dump`，`sim 50` 仍然“通过”，但请求级问题将无法定位——建议把 adapter 日志按同一命名落盘。

### 8.4 验收顺序

1. `nm -DC` 符号集与 §2.4 一致（名字集合，不比个数）。
2. `cd esl/TOP/top_Davinci/export_dv200_12top_2bot && LD_LIBRARY_PATH=$PWD/../lib ./sim 50` → `whole system exit at cycles : 50`（实测基线；`LD_LIBRARY_PATH` 必须指向 `export_dv200_12top_2bot/../lib`，
   写成别的相对层级会因 `liblzma.so.0` 找不到而启动失败）。注意 `TUniSchd::tickUnits/tickWorkThread`
   先把 `m_cycleCnt` 加到 1 再跑，而 `TUniSchd::work/xfer(threadId)` 在 `runCycleCnt == 0` 时直接返回（`TUniSchd.cpp:160-171,300-330,340-353`），
   所以**第 1 个周期所有单元都不动**；`sim N` 实际推进 `N-1` 个周期，外部实现的逐周期计数要从这里对齐。
3. **全核日志落地**（替代只查首核）：`log_ca/` 下 `core<id>.wrapper_log.dump` 与 `core<id>_summary_log` 的数量都等于核数
   （实测 `sim 50`：120/120）；每个 `wrapper_log.dump` 第 2 行都是 `Core <id> (CA) init with config file: <绝对路径>, thd_id=<id>` 且
   `thd_id == id`（实测 120 行全部相等，`sed -E 's/.*Core ([0-9]+) \(CA\).*thd_id=([0-9]+).*/\1 \2/' | awk '$1!=$2'` 输出为空；
   调度线程映射错位时这里第一个暴露）。只有 `core0.wrapper_log.dump` 会带 `SRC_RELEASE_TAG/CFG_RELEASE_TAG`，
   必须与 `version.h` 的 `SRC_RELEASE_TAG` 一致（§2.3），否则 `PEM_ASSERT` 只会在首核触发。
4. **端口/ID 抽查**：在 `sim 50` 日志里抽 1 个 TOP 核，确认它的 2 个 CHI 端口都在 `manyring.csv` 与 `port_aic.toml` 的表中，
   且 `core_id = m_startCoreId + k`（`SoC.cpp:99-108`）；BOTTOM 若启用，按 §2.2 的“每个端口一核 + 独立 `davinciId` 公式”重算。
   注意 `manyring.csv` 的 `ConnectDev AIC 0x<N>` 里的 `0x<N>` 是**端口号**，不是 `core_id`——TOP 上核 `k` 用端口 `0x<2k>`、`0x<2k+1>`，
   而 `davinciId` 是连续区间，两者只在核 0 时才同时从 0 开始。
5. **基线用例（决策 #7）**：用 `esl/TOP/top_Davinci/export_dv200_12top_2bot/microBenchTest-v200.py` 跑 `case/mbtest_af01_nz_req256_stride512_tsize64512_rd903168_wr903168_loop1_atomic0/`
   （120 核、`group_dim=2`/`group_slice=60`，结构见 §7）确认 120 个 block 全部完成，再按 §5 比对 PMU。该脚本的 `-LD` 目录必须**事先不存在**
   （`microBenchTest-v200.py:229-232`，脚本内 `assert not os.path.exists(logDir)`），否则启动即失败；只有带 `debug` 参数时才调用
   `modifiy_aic_level()` 改核内日志级别（`:215-216`）。它每次只跑 `./run.csh 0 run 16`，即 `sim 16` → 实际只推进 15 个周期（§8.4 第 2 条），
   **不可能跑完 AF01**：基线要改成足够大的周期数，无 csh 环境下就先把 `case/top.toml` 改成
   `chip0.die0 ./case/mbtest_af01_nz_req256_stride512_tsize64512_rd903168_wr903168_loop1_atomic0/ sq_top.toml`，再 `LD_LIBRARY_PATH=$PWD/../lib ./sim <cycles>`（或不改 case 用 `csh run.csh 0 run <threads> <cycles>`：
   `run.csh:31-42` 里第 3 个参数是 `threadCnt`（写进 `soc_mp.cfg` 的 `esl_top_thread_cnt`，影响的是线程池而不是核数，见 `SoC_MP.cpp:268-271`），
   第 4 个参数才是 `runCycle`，缺省 10；`run.csh:101` 用 `./sim $runCycle` 启动）。PMU 文件的前提同 §5.3 第 6 条（`LOG.perf_event_log=true` + `LOG.perf_rveccores` 含目标子核）。

### 8.5 源码索引

- 包装层：`esl/MODEL/Davinci/src/TDavinciWrap.cpp:160-181`（`getAicPtr`、`work_phase`/`xfer_phase` 两个调用序）、`esl/MODEL/SoC_MP_1982/src/SoC.cpp:95-125`（例化与回调绑定）、`:128-131`（MPT）
- 核本体：`esl/MODEL/Davinci/davinci_model_v350_supercube/src/model_wrapper/core_wrapper/core_wrapper.cpp:156-197`（`work`/`xfer` 累积步进）、`core_esl_inf.{h,cpp}`（`checkDispatch` 置位）
- 事务适配：`esl/MODEL/Davinci/davinci_model_v350_supercube/src/model_wrapper/pem_adapter/pem_adapter.cc:198-221`（`xfer` 处理顺序）、`:425-438`（读数据）、`:522-536`（响应）、`:600-690`（请求与握手）
- 边界接口：`esl/MODEL/Davinci/src/TEslIntf.cpp:158-186`（PV）、`:219-390`（`receiveReq`）、`:502-512`（dump/ZPT）、`esl/MODEL/Davinci/include/TEslIntfBase.h`
- 调度：`esl/MODEL/ParSim/src/TUniSchd.cpp:298-329`（单线程 `tickUnits`）、`:331-353`（多线程 `tickWorkThread`）
- CHI 包装层断言位：`esl/MODEL/SMMU/src/ChiWrapper.cpp:1426-1431`（`pushWrDat`）、`:1966`（`popRDat`）、`:630-634,650-654`（chnl 越界）


## 7. 源码/配置索引

- `esl/MODEL/SoC_MP_1982/src/SoC.cpp:95-122`（TOP die AIC 例化与回调绑定）、`:280-291`（BOTTOM die）、`:2254-2312`（core/port 互查与 SPR 读写）
- `esl/MODEL/Davinci/davinci_model_v350_supercube/src/model_wrapper/core_wrapper/core_wrapper.{h,cpp}`（work 156-176、xfer 179-197）
- `esl/MODEL/Davinci/include/TDavinciWrap.h`、`esl/MODEL/Davinci/src/TDavinciWrap.cpp`（构造 23-96、`getChiPort` 145-148、`work_phase`/`xfer_phase` 168-181）
- `esl/MODEL/Davinci/include/TEslIntfBase.h`、`esl/MODEL/Davinci/src/TEslIntf.cpp`（构造 25-41、PV 158-181、请求 219-390、ID 生成 311-313）
- `esl/MODEL/Davinci/src/TDavinciCfg.cpp:1`、`esl/MODEL/Davinci/include/CubeWrapper.h:7`（非 `PEM_MODEL` 路径；外部实现必须走 `PEM_MODEL` 路径）
- `esl/MODEL/build_dv200_singleModule.csh:109-127`（`Davinci` 模块构建）、`esl/MODEL/build_one_module_worker.csh:46,49`（`PEM_MODEL=1`）
- `esl/TOP/top_Davinci/export_dv200_12top_2bot/Makefile:99-145`（`LIBRARIES`）、`run.csh:52-58`（`make` 分支：先 `source copy_lib.csh:54`、再 `make clean`/`make`）、`run.csh:100`（`./sim $runCycle`）、`copy_lib.csh:11`（`corePath`）、`:37`（`cp $corePath/build/lib/*.so`）
- `BIU_AICore_req_t` 定义在 `esl/MODEL/Davinci/davinci_model_v350_supercube/src/common_inc/DavinciCommon.h:9-35`（顶层 `Davinci/include` 未提供同名头，外部实现需指明引用来源）。
- `esl/MODEL/Davinci/davinci_model_v350_supercube/src/model_wrapper/core_wrapper/core_esl_inf.{h,cpp}`
- `esl/MODEL/Davinci/davinci_model_v350_supercube/src/pem/unit/{biu,mte,cube,vec,simt,sc,seq,ccu,mem}/`
- `esl/TOP/top_Davinci/export_dv200_12top_2bot/etc/davidV200_cloud_config.toml`（`[BIU]` 396、`[MTE]` 828、`[VEC]` 1185、`[CUBE]` 1189、`[L1]` 1290、`[UB]` 1314、`[SIMT]` 1667）
- `esl/TOP/top_Davinci/export_dv200_12top_2bot/parameter_AI_top/aic_chi_wrap.csv`
- `esl/MODEL/Davinci/davinci_model_v350_supercube/src/model_wrapper/aic/pem_aic_core_utils.cc:496-533`（`init_spr_map`）、`esl/MODEL/Davinci/davinci_model_v350_supercube/src/model_wrapper/aic/pem_aic_core.cc:86-108`（parsim work）、`esl/MODEL/Davinci/davinci_model_v350_supercube/src/common/tm_engine/kernel/tm_sim.cc:1136-1147`（`tm_init_esl`）、`:1159`（`tm_work`）、`:1170`（`tm_work_free_run`）、`:1120-1133`（线程号映射）
- `esl/TOP/top_Davinci/export_dv200_12top_2bot/parameter_AI_top/ring_cfg/{manyring.csv,port_aic.toml}`
- `esl/TOP/top_Davinci/export_dv200_12top_2bot/parameter_AI_top/TopologyAndIDMap.cfg:25,35,85,89,112`
- `esl/MODEL/Davinci/davinci_model_v350_supercube/src/common/pmu/pmu.cc:1155-1212`（`su_perf_summary`，按 `LOG.perf_rveccores` 过滤）、`:1035-1055`（`perf_pmu_log`）
- `esl/TOP/top_Davinci/export_dv200_12top_2bot/log_ca/core*_summary_log`、`core<id>.wrapper_log.dump`（运行时生成，不入库；`core<id>.<subcore>_su_perf_summary_log`
  只在 `perf_rveccores` 含该子核且 kernel 正常结束时生成，文件名格式见 `pmu.cc:1195-1198`）
- `esl/TOP/top_Davinci/export_dv200_12top_2bot/case/top.toml`（工作树当前指向 `case/mbtest_d03_req128_stride4096_rd1835008_wr0_loop1_atomic0/ sq_top.toml`，第 2 行为空、**没有** `chip0.die0` 行，`./sim` 不会加载用例，见 §5.3 第 6 条）、
  `case/mbtest_af01_nz_req256_stride512_tsize64512_rd903168_wr903168_loop1_atomic0/`（决策 #7 的基线 workload；结构见下方）
- 基线 workload 结构（仓库事实）：`export_dv200_12top_2bot/case/` 下只有 `mbtest_af01_nz_req256_stride512_tsize64512_rd903168_wr903168_loop1_atomic0`、`mbtest_d03_req128_stride4096_rd1835008_wr0_loop1_atomic0`
  两个用例目录（外加 `case/top.toml`）。两者结构相同：`sq_top.toml`（`name="sq_top"`，SQ/CQ/swap 基址 `0x8008000000`/`0x8010000000`/`0x8020000000`，
  `[[sq]] name="mb_test" id=0`）→ `mb_test_sq.toml`（`sqe_type="AIC"`、`id=0`）→ `mb_test_self_task.toml`。
  基线 af01 的 `mb_test_self_task.toml`：`block_dim=120`、`group_dim=2`、`group_slice=60`、`schem=1`（即 `SM_BATCH`，`sqe_desc.h:19-24`）、`latency=1`、
  `hbm_para_addr = sub_hbm_para_addr = 0x9080000000`、`simt_dcu_sm_size=0x20000`、18 个 `[[input_para_array]]` + 1 个 `[[output_para_array]]`
  （`para_offset` 0..18，全部 `size=0xceb8000`、`hbm_para_offset_en=1`；output 落在 `0x90d9d70000`）、
  `[BIN] test_double_buffer_nz_self.bin @ 0x9040000000`（1136 字节，`test_double_buffer_nz_self.S` 为 290 行反汇编，单个 `matmul` 函数，含 `MMAD.f162f32`、
  `MOV_OUT_TO_L1_ALIGN_V2.b16`、`FIX_L0C_TO_OUT.f32`、`GET_NEXT_TASK`/`END`）。
  参数块由 `STARS_TEST::construct_aic_sqe()` 以 `directWrite(0, 0x9080000000, (max_param_offset+1)*8)` 一次写入（`stars_test.cpp:363-664`，写参数块在 `:655-660`；`size` 字段只用于 `ast_output_array`，
  普通 PARA 只取 `addr`；af01 的 `max_param_offset` 是 18，故写 152 字节）。d03 的差异只是 23 个输入参数、标题 `d03_self`。
  两个用例都是一次铺满 120 核（`block_dim=120` = 实测核数，`group_dim=2 × group_slice=60` 让每个 die 各领 60 个 block），与 §3.4 的“120 核 / 120 线程”
  一一对应；外部实现若减少核数，必须同步改用例的 `block_dim`（`SM_BATCH` 下 `get_core_id()` 在 `blkdim > 空闲核数` 时直接返回 `0xffffffff`，`stars_block_scheduler.cpp:226-247`），
  否则整批 block 都不会下发。
  AF01 用例目录里**没有** `test_aic_access_v310_self.{S,cce,bin}`，后者只存在于 d03 目录，是 V310 时代
  编译出的 AIC 程序，**其 ISA 版本与 `isa_version=11100` 是否一致待确认**（与决策 #4 同一问题）。
