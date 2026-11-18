# 05 Memory 子系统：外部实现方案

> English version: `en/05_memory_subsystem.en.md`

## 1. 文档定位与证据分级

本文覆盖 DV200 的存储子系统，分为三层：

1. **功能/后门存储**：`esl/MODEL/Memory` 的 `MemoryModule`（PV/TLM 稀疏页内存）。
2. **时序存储（默认）**：`esl/MODEL/HBM_121` 的 `LPSystemTop` + `LPINTF` + DRAMSim `MemorySystemTop`。
3. **DDR 接口**：`esl/MODEL/ddr_interface` 的 `TDdrInt` / `AXIPort`，连接 HHA 与 HBM。

备选路径：`HBM3E`（`Makefile` 未定义 `USE_HBM_V121` 时）与 `LPDDR_1982`。

- **仓库事实**：上述源码、`parameter_base/public.ini`、`parameter_base/HBM/hbmsystem.ini`、`hbm3_9600M.ini`、`run.csh`、`Makefile`。
- **外部实现建议**：为替换存储模型给出的工程建议。
- **待确认**：代码/配置不足以确定的项。

## 2. 模块职责、实现边界与集成依赖

### 2.1 职责

| 层 | 职责 | 边界 |
|---|---|---|
| `MemoryModule` | 功能级读写（Fetch/Store/Clear/Comp）、AIC 回调、TLM PV 后门 | 不做时序、不做带宽/延迟建模 |
| `LPSystemTop` | HBM 通道顶层：DDR 接口、DMC 通道、TDM 通道调度 | 不做 CHI 协议；由 `TDdrInt` 对接 HHA |
| `LPINTF` | 每通道封装 DRAMSim `MemorySystemTop`，注册读写回调 | 不做地址映射（由上层 DMC 负责） |
| `TDdrInt` | AXI AW/W/B/AR/R 五通道接口 | 不做 DRAM 时序 |
| `AXIPort` | AXI 端口信号与 opposite_port 对接 | 纯信号层 |

### 2.2 实现边界

- `MemoryModule` 是**功能旁路**，与周期级 HBM 模型可并存；PV 访问优先走 AIC 回调（若注册）。
- `HBM_121` 是**默认时序模型**（`run.csh` 设 `USE_HBM_V121=1`）。
- `HBM3E` 是 `Makefile` 默认 `MEM_PATH`（未定义宏时）；`LPDDR_1982` 为备选。
- HHA 的 DMC 接口通过 `TDdrInt` 与 HBM 模型交互。

### 2.3 外部实现方式与集成依赖

**外部实现建议**：

- 功能层：保留 `MemoryModule` 的 PV/TLM 接口，外部实现可用稀疏页内存或共享内存。
- 时序层：用 DRAMSim 或自研 DRAM 模型替换 `HBM_121`，需保持 `TDdrInt` 的 AXI 接口与 `LPSystemTop` 的通道/TDM 语义。
- 若替换为真实 HBM 控制器 RTL，需提供 AXI 从端口与 DFI 时序模型。

**集成依赖**：

- HHA → `TDdrInt` → `LPSystemTop` → `LPINTF` → DRAMSim。
- `MemoryModule` 通过 TLM `pv_tgt_ptr` 与外部设备/PV 接口交互。
- 配置：`public.ini`（`SYSTEM_CONFIG="hbmsystem"`）、`HBM/hbmsystem.ini`（`DDR_TYPE="hbm3"`、`DMC_RATE=9600`）、`HBM/hbm3_9600M.ini`（时序参数）。
- 构建：`run.csh:28,58` 使用 `USE_HBM_V121=1`；`Makefile:58-67` 选择 `HBM_121/DDR_MST` 或 `HBM3E`。

## 3. 对外接口

### 3.1 `MemoryModule`（功能层）

- 单例；接口 `IMemoryAccessor`：
  - `Fetch` / `Store` / `rx_pv` / `RegisterAicRd` / `RegisterAicWrCb`。
- 构造（`MemoryModule.cpp:24-72`）：创建 `Config`、`HHAProxy`、`memory`；TLM `pv_tgt_ptr`；`LoadMemory`。
- `recv_info_from_dev`（`MemoryModule.cpp:74-164`）：处理 Fetch/Store/Clear/Comp；Fetch/Store 优先走 AIC 回调。
- 存储实现 `Memory/include/ddr_memory.h:43-79`：page-based sparse memory，`dir3[HHA_SIZE3]`，`fetch/store/clear/findpage/makepage/load_image/load_checkPoint`。
- 配置 `MemoryConfig.h:9-49`：读取 `parameter` 与 `soc.cfg`。

### 3.2 `LPSystemTop`（时序层顶层）

- 继承 `ChiModule`/`SimulatorObject`。
- 成员（`LPSystemTop.h:58-175`）：`m_ddrInt`、`m_dmcChlTop`、`m_itlCmdBuff`、`m_itlDataBuff`、TDM 状态、`ChgrtInfo`。
- 构造（`LPSystemTop.cpp:27-104`）：priority=15；`num_channels=m_socCfg.m_numChnnels`；读取 `parameter_base/public.ini`、`pi_tdm.ini`（`readTdmParameters()`，`LPSystemTop.cpp:775`）；断言 `socCfg.m_ddrVersion == "hbm_v121"`；创建 `TDdrInt` 与每通道 `LPINTF`。
- `work_phase()`（`LPSystemTop.cpp:699-741`）：
  ```
  m_ddrInt->work_phase()              # AXI 端口时钟推进
  #ifdef HBM_CH_SPLIT
      ChSplit_DDRIntSlvArAw();        # 否则 DDRIntSlvArAw()
  #endif
  DDRIntSlvW() / DDRIntSlvWready()
  #ifdef HBM_CH_SPLIT
      ChSplit_DDRIntSlvAready(); # 否则 DDRIntSlvAready()
  #endif
  DDRIntPushWrsp() / DDRIntSlvPopRdDat()
  while (socTime > dmcTime) {          # 严格大于，避免漏掉首个 DMC 周期
      step();
      dmcTime += hbmDmcClkPeriod;      # 先累加时间
      dmc_update();                    # 再更新 DMC 状态
      if (now() % 1 == 0) {
          DDRIntSlvR();
          #ifdef HBM_CH_SPLIT
              ChSplit_DDRIntPushReq(); # 否则 DDRIntPushReq()
          #endif
          DDRIntPushDat() / DDRIntSlvWrsp() / DDRIntSlvRrsp()
      }
  }
  ```
- DMC 时钟周期 `m_hbmDmcClkPeriod` 来自 `socCfg`；参考工程 `hbm_dmc_clk_frequency=1.6`（`TopologyAndIDMap.cfg:43`）。`HBM_CH_SPLIT` 编译宏会切换 AR/AW 与 REQ 推送为分通道版本。
- `dmc_update()`（`785-798`）：`updateTDM()` + 每通道 `m_dmcChlTop[i]->update()` + `chgrt_ctrl()`（`chgrt_ctrl` 定义于 `1040`）；`TDM_BYP` 为真时跳过 `chgrt_ctrl`。
- `updateTDM()`：TDM 状态机（IDLE/IDLE2BUSY 等），按 `TDM_TH`、`TDM_IDLE_TH` 等参数调度通道。

### 3.3 `LPINTF`

- 构造（`LPINTF.cpp:16-34`）：创建 `DRAMSim::MemorySystemTop(mem_id+ch_id, logModuleName, "./parameter_base", "./log/HBMCLog")`，注册 `dmc_read_cb` / `dmc_write_cb` / `dmc_rdata_cb` 三个回调（`RegisterCallbacks`）。

### 3.4 DRAMSim `MemorySystemTop`

- `HBM_121/DDR_MST/MemorySystemTop.cpp:44-120,408-447`：
  - 读取 `parameter/public.ini` 的 `SYSTEM_CONFIG`。
  - 按 `hbmsystem` 路径读取 `HBM/hbmsystem.ini`、`HBM/<DDR_TYPE>_<DMC_RATE>M.ini`、`HBM/<vendor>_<capacity>gb_*.ini`。

### 3.5 `TDdrInt`（AXI）

- `ddr_interface/include/ddr_int.h:20-92`：
  - AW/AR/B/W/R 通道的 `send/get/ready` 接口。
  - `work()` / `xfer()`。
- `ddrAXIPort.h:20-120`：`AXITransfer` / `AXIPort`，`opposite_port`、`do_update`、`clear_valid_signals`。

### 3.6 参数（参考工程）

**`public.ini`（DMC/DRAM 行为）**：

| 参数 | 值 | 含义 |
| --- | --- | --- |
| `SYSTEM_CONFIG` | `"hbmsystem"` | 系统配置文件名 |
| `STATE_LOG` | true | 状态日志 |
| `STATE_TIME` | 1000 | 状态日志间隔（DFI clock） |
| `PRINT_BW` | false | 带宽打印 |
| `ECC_MERGE_ENABLE` | false | Inline ECC 合并开关（`hbmsystem.ini`/`public.ini`） |
| `PRINT_BW_WIN` | 1000 | 带宽窗口（ns） |
| `PERFECT_DMC_EN` | false | 理想 DMC |
| `INTLV_LOG_SIZE` | 9 | 交织地址位宽 |
| `ZHUQUE_ENABLE` | true | 朱雀调度 |
| `ZHUQUE_BA_MODE` | 48 | bank/bank-group 模式 |

**`pi_tdm.ini`（通道 TDM 调度）**：

| 参数 | 值 | 含义 |
| --- | --- | --- |
| `TDM_BYP` | false | 为真时跳过 `chgrt_ctrl` |
| `TDM_IDLE_TH` | 16 | 空闲判定阈值 |
| `TDM_TH` | 159 | TDM 周期阈值 |
| `TDM_IDEL2BUSY_CH1/2/3_TH` | 63 / 95 / 127 | 通道 1/2/3 的 idle→busy 阈值 |

**`HBM/hbmsystem.ini`**：

| 参数 | 值 | 含义 |
| --- | --- | --- |
| `NUM_CHANS` | 1 | 通道数 |
| `NUM_PFQS` | 1 | PFQ 数 |
| `DDR_TYPE` | `"hbm3"` | DRAM 类型 |
| `DMC_RATE` | 9600 | 数据率（Mbps） |
| `DRAM_VENDOR` | `"ss"` | 厂商 |
| `EXEC_NUMBER` | 2 | 执行数 |
| `TIMEOUT_PRI_RD/WR` | `[256,...,3072]` | QoS 超时 |
| `PRIORITY_PASS_ENABLE` | true | 优先级透传 |
| `QOS_POLICY` | 1 | QoS 策略 |

**`HBM/hbm3_9600M.ini`**（关键时序）：

| 参数 | 值 |
| --- | --- |
| `JEDEC_DATA_BUS_BITS` | 32 |
| `DMC_DATA_BUS_BITS` | 256 |
| `WCK2DFI_RATIO` | 4 |
| `BL` | `[8]` |
| `tDFI` | 0.834 |
| `RL` | 37 |
| `WL` | 9 |
| `tRCD` | 22 |
| `tRPpb` | 23 |
| `tCCD_S/L` | 1 / 3 |
| `tFAW` | 12 |

### 3.7 上下游

- 上游：HHA（`m_pDdrInf`）→ `TDdrInt`（AXI）。
- 下游：`LPSystemTop` → `LPINTF` → DRAMSim。
- 旁路：`MemoryModule`（PV/TLM）。

## 4. 内部结构与关键处理流程

### 4.1 `MemoryModule`

- 单例，持有 `Config`、`HHAProxy`、`memory`。
- `recv_info_from_dev` 按命令分发：
  - `Fetch`：优先 AIC 回调；否则 `memory.fetch`。
  - `Store`：优先 AIC 回调；否则 `memory.store`。
  - `Clear` / `Comp`：对应内存操作。
- `ddr_memory` 稀疏页：`findpage`/`makepage` 按需分配；`load_image`/`load_checkPoint` 支持镜像加载。

### 4.2 `LPSystemTop`

- 每通道一个 `LPINTF`，每 `LPINTF` 一个 DRAMSim `MemorySystemTop`。
- `work_phase`（`LPSystemTop.cpp:699-741`）内按 `m_hbmDmcClkPeriod` 追赶 SoC 时间。
- `dmc_update`（`785`）先做 TDM 通道调度（`updateTDM`，`800`），再更新每通道 DMC，最后 `chgrt_ctrl`。
- TDM 状态机：IDLE → IDLE2BUSY → BUSY → IDLE；按 `TDM_IDLE_TH`、`TDM_TH`、`TDM_IDEL2BUSY_CH*_TH` 控制。
- `ChgrtInfo` 记录通道组状态（`isChannelsEmpty`、`idle_end`、`tdm_state`）。

### 4.3 `TDdrInt`

- AXI 五通道独立握手；`AXIPort` 通过 `opposite_port` 与对端连接。
- `do_update`/`clear_valid_signals` 管理 valid/ready 时序。
- `work_phase()` / `xfer_phase()` 见 `ddr_int.cpp:37`、`42`；由 `LPSystemTop` 在 `work_phase`/`xfer_phase`（`LPSystemTop.cpp:699`、`743`）中驱动。

### 4.4 异常与边界

- **通道空/忙**：TDM 状态机根据 `isChannelsEmpty` 切换；空通道进入低功耗。
- **超时**：`TIMEOUT_PRI_RD/WR` 提升 QoS。
- **刷新**：`AREF_EN`、`PBR_EN`、`SBR_*` 系列参数控制刷新策略。
- **ECC**：`ECC_MERGE_ENABLE=false` 默认关闭。
- **地址越界**：`MemoryModule` 自身读取 `pv_check_low_addr` / `pv_check_high_addr`（配置键 `hha_pv_check_low_addr` / `hha_pv_check_high_addr`，`MemoryConfig.cpp:41-42`），仅用于命中窗口内打印 PV 日志（`MemoryModule.cpp:90-119`），不做读写拦截；HHA 侧另有同名 `p_pv_check_*`（`MATA/hha_common.cpp:320-321`）。越界读写本身是否断言/报错**待确认**。
- **DDR 类型不匹配**：`DDR_TYPE` 与 ini 文件名必须一致，否则加载失败。

### 4.5 配置与扩展性

- 通道数 `NUM_CHANS`、`m_numChnnels` 可扩展；需同步 `LPSystemTop` 的 `m_dmcChlTop` 与 `LPINTF` 数组。
- DRAM 类型/速率/厂商通过 `hbmsystem.ini` 切换；时序参数在 `<type>_<rate>M.ini`。
- 备选路径：`HBM3E`（`Makefile` 默认）、`LPDDR_1982`（`Makefile:209` 包含路径）。
- `MemoryModule` 的稀疏页大小与镜像加载可扩展。

## 5. 性能对齐方案

### 5.1 性能目标与关键指标

| 指标 | 定义 | 依据 |
| --- | --- | --- |
| 带宽 | `DMC_DATA_BUS_BITS=256` × `DMC_RATE=9600Mbps` / 8 × 通道数 | `hbm3_9600M.ini`、`hbmsystem.ini` |
| 延迟 | `RL=37`、`WL=9` + DMC 队列延迟 | `hbm3_9600M.ini` |
| 吞吐 | 每 DFI 周期命令/数据数 | `WCK2DFI_RATIO=4`、`BL=[8]` |
| 并发 | 通道数 × bank 数 × 队列深度 | `NUM_CHANS`、`EXEC_NUMBER`、bank 配置 |
| 效率 | 带宽利用率、page hit 率、刷新开销 | `PRINT_BW`、`STATE_LOG`、DRAMSim 统计 |
| 资源占用 | 队列深度、bank 数、通道数 | `NUM_PFQS`、`ZHUQUE_BA_MODE` |

**理论峰值带宽（参考）**：
- 单通道：256 bit × 9600 Mbps / 8 = 307.2 GB/s（DMC 侧）。
- 多通道按 `NUM_CHANS` 线性放大；实际受 TDM、刷新、bank 冲突影响。

### 5.2 对齐依据与对比对象

- **对齐依据**：`public.ini`、`hbmsystem.ini`、`hbm3_9600M.ini` 参数与 DRAMSim 统计。
- **对比对象**：
  - 外部 HBM 模型的峰值/有效带宽 vs 上述理论值。
  - 外部模型的读延迟 vs `RL=37`（DFI clock）。
  - 外部模型的刷新/bank 调度行为 vs `AREF_EN`、`PBR_EN`、`ZHUQUE_*` 配置。
- **功能层对比**：`MemoryModule` 的读写结果与外部功能模型逐地址比对。

### 5.3 验证方法

1. **短仿真**：`csh run.csh 0 run [threads] [cycles]`，检查干净退出与 `whole system exit at cycles`。
2. **HBM 日志**：`log/HBMCLog/HBMC_*_state.txt`（`STATE_LOG=true`、`STATE_TIME=1000`）。
3. **带宽打印**：`PRINT_BW=true`、`PRINT_BW_WIN=1000`（ns）。
4. **HA 日志**：`log/HALog/HA_*_state.txt` 的 DDR bandwidth 统计，与 HBM 侧交叉验证。
5. **功能层**：`MemoryModule` 的 PV 读写与镜像加载（`load_image`/`load_checkPoint`）比对。
6. **回归**：`basic_regression_test.sh`。
7. **基线**：仓库现有 `log/HBMCLog/HBMC_*_state.txt` 为短跑空载（Total/Dmc bandwidth 与 efficiency 均为 0），仅用于确认带宽/效率统计口径；基线 workload **待确认**。

## 6. 实现风险、待确认问题与假设

### 风险

- **默认路径混淆**：`run.csh` 用 `HBM_121`，`Makefile` 默认 `HBM3E`；外部实现需明确对齐对象。
- **AXI 握手偏差**：`TDdrInt` 的 valid/ready 时序错误会导致 HHA 侧挂死。
- **TDM 调度**：通道组状态机与 `ChgrtInfo` 语义复杂，误配会导致通道饥饿。
- **DRAM 参数**：`DDR_TYPE`/`DMC_RATE`/`DRAM_VENDOR` 与 ini 文件名不一致会加载失败。
- **功能/时序不一致**：`MemoryModule` 与 HBM 模型的数据若不同步，PV 校验会失败。
- **刷新/功耗**：`AREF_EN`、`PBR_EN`、`SBR_*` 配置影响带宽与延迟，需与目标 DRAM 对齐。

### 待确认

- （已确认部分）`LPSystemTop` 的通道数来自 `socCfg.m_numChnnels`（`LPSystemTop.cpp:38`），后者解析自 `TopologyAndIDMap.cfg:19-20` 的 `ddr_version hbm_v121` / `mbridge_channels 2`（`chi_common.cpp:718-721`）；即是 2 通道。`hbmsystem.ini` 中的 `NUM_CHANS=1` 由 DRAMSim `MemorySystemTop` 内部读取（`MemorySystemTop.cpp:119`），两者关系为「每 DMC 实例的通道数 vs SoC 侧 AXI 通道数」，精确映射**待确认**。
- `MemoryModule` 与 HBM 模型的数据同步机制。
- `HBM3E` 与 `LPDDR_1982` 的启用条件（已确认）：`Makefile:58-67` 中定义 `USE_HBM_V121` 时选 `HBM_121/DDR_MST`+`HBM_121/src`（库 `LpddrWrap`、`dramsim`），否则选 `HBM3E`（库 `lpddrsim`）；`run.csh` 的 `make` 分支传入 `USE_HBM_V121=1`。`LPDDR_1982` 仅作为头文件搜索路径（`Makefile:209`），未看到独立链接开关。两者的行为/参数差异**待确认**。
- 性能基线 workload 与目标数值。
- DRAMSim 版本与外部实现的兼容性。

### 假设

- 外部实现保持 `TDdrInt` 的 AXI 接口语义。
- 配置沿用 `export_dv200_12top_2bot/parameter_base`。
- 功能层与时间层可独立替换。

## 7. 源码/配置索引

- `esl/MODEL/Memory/api/MemoryModule.h`、`MemoryCommon.h`、`IMemoryAccessor.h`、`IHHA_Memory.h`、`MemoryConfig.h`
- `esl/MODEL/Memory/src/MemoryModule.cpp`（单例 19-23、构造 24-44、`RegistorHHA`/`LoadMemory` 50-72、`recv_info_from_dev` 74-135、`rx_pv` 137-148）
- `esl/MODEL/Memory/include/ddr_memory.h`（43-79）
- `esl/MODEL/HBM_121/src/LPSystemTop.h`（58-175）、`LPSystemTop.cpp`（构造 27-104、`work_phase` 699-741、`dmc_update`/`updateTDM`）
- `esl/MODEL/HBM_121/src/LPINTF.cpp`（16-34）
- `esl/MODEL/HBM_121/DDR_MST/MemorySystemTop.cpp`（44-120、408-447）
- `esl/MODEL/ddr_interface/include/ddr_int.h`（20-92）、`ddrAXIPort.h`（20-120）
- `esl/TOP/top_Davinci/export_dv200_12top_2bot/parameter_base/public.ini`
- `esl/TOP/top_Davinci/export_dv200_12top_2bot/parameter_base/pi_tdm.ini`
- `esl/TOP/top_Davinci/export_dv200_12top_2bot/parameter_base/HBM/hbmsystem.ini`
- `esl/TOP/top_Davinci/export_dv200_12top_2bot/parameter_base/HBM/hbm3_9600M.ini`
- `esl/TOP/top_Davinci/export_dv200_12top_2bot/run.csh:28,58`
- `esl/TOP/top_Davinci/export_dv200_12top_2bot/Makefile:58-67,209`
- `log/HBMCLog/HBMC_*_state.txt`
