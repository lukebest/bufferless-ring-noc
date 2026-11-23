# 08 Interleaving（地址交织）：外部实现方案

本文覆盖 DV200 中“同一物理地址空间内的地址交织（interleaving）”的全部实现点（含各部分是否在参考工程实际生效）：DAW 的 HHA / COC / 3DIO 交织、COC 内部的 pipe/set/channel 交织、HHA/L2Buf 的 bank 与非对称交织（含 L2 实例去交织）、L3TAG 的 CQ 与 `HHA_host` 交织（`#if 0` 死代码单列）、share-mode 与核内 BIU/MTE 的交织口径，并给出外部实现时需要复刻的规则、参数、验证方法与风险。

- **仓库事实**：`esl/MODEL/Utility/TDaw.cpp`、`esl/MODEL/TOP_DIE/COALESCE_BUFFER/src/CoalesceBuf.cpp`、`esl/MODEL/MATA/hha_common.cpp`、`esl/MODEL/L2Buffer/src/TL2Config.cpp`、`esl/MODEL/L3TAG/src/LLC_core.cpp`、`esl/MODEL/AddrIntlv/src/addr_interleave.cpp`，以及参考工程的 `parameter_AI_top/daw.cfg`、`parameter_AI_bottom/daw.cfg`、`parameter_AI_top/coalesce_buffer.cfg`、`parameter_AI_bottom/hha.conf`、`parameter_AI_bottom/L2Buf.csv`、`parameter_AI_bottom/l3tag_common.csv`、`parameter_AI_*/TopologyAndIDMap.cfg`（均在 `esl/TOP/top_Davinci/export_dv200_12top_2bot/` 下）。
- **外部实现建议**：为替换实现 / 外接拓扑给出的工程建议与取舍，属于推断。
- **待确认**：现有代码/配置不足以确定的项，明确列出，不做臆造。

## 1. 文档定位与证据分级

**要解决什么**：外部复刻 DV200 拓扑（或在外部核/外部内存子系统上接回 ESL）时，必须让“同一个物理地址”在所有节点上算出同一个 home HHA、同一个 COC、同一条 3DIO、同一个 L2 bank、同一组 DRAM 通道与 bank。任何一层交织规则不一致，表现为负载分布不均（某几个 HA/L2 bank 饱和）、cross-partition 流量异常或 DRAM 通道倾斜，而功能结果仍然正确——这正是最容易被“只测功能”漏掉的问题。

**证据分级**：

- **仓库事实**：可在代码、配置或日志中直接核对的规则与数值，标注 `file:line`。
- **外部实现建议**：如何把这些规则落到外部模型/数据结构里，以及哪些可以简化。
- **待确认**：代码中只是“读配置但不使用”、配置项在参考工程缺失、或注释与实现不一致的地方。

**适用范围**：

- 参考工程 `export_dv200_12top_2bot`（chip_version 1982，DV200），12 颗 top die + 2 颗 bottom die。
- 交织粒度由 `interleave_log_size`（`parameter_AI_top/TopologyAndIDMap.cfg:174`、`parameter_AI_bottom/TopologyAndIDMap.cfg:176`，参考工程均为 `9`，即 512B）统一决定；其它导出工程可能不同。
- 源/目的为 TOP die 的访问使用 `parameter_AI_top/daw.cfg`，源/目的为 BOTTOM/全局的访问使用 `parameter_AI_bottom/daw.cfg`；两份 `daw.cfg` 的 `hha_intlv_mode` 都是 `4`（IPoly 2-level，`parameter_AI_top/daw.cfg:24`、`parameter_AI_bottom/daw.cfg:11`）。

## 2. 职责、实现边界与集成依赖

### 2.1 interleaving 在系统中的位置

```text
VA ──(SMMU 译码得到 PA)──> PA
PA ──(DAW：路由到 1 个 home HHA，并给出 COC/3DIO 索引)──> TOP die COC ──> TOP Ring ──> 3DIO/SLLC ──> BOTTOM Ring
PA ──(HHA：home bank(pipe)、L2Buf 实例、D2D RM bank)──> L2Buf bank / DMC 通道 / DRAM bank
PA ──(L3TAG：CQ、DDR 端口、share-mode L3 片)──> 对应队列/端口
```

| 层 | 交织对象 | 外层产出的“交织 ID” | 实现位置 |
| --- | --- | --- | --- |
| SMMU | 请求切片：按 512B（`bus_size_inLogReqSize = log2(512B / flit 宽度)`）切数据 flit，`flit_ccid` 只表示片内偏移；**不做地址交织** | 512B 片内 flit 的 `flit_ccid` | `esl/MODEL/SMMU/src/TPktGen.cpp:1433-1457`、`:2067-2080` |
| DAW（v200） | home HHA、DMC/pipe、COC super/local pipe、COC bank、3DIO 的 ioPort、COC ring port | `haId/haPipId/cobRingPortIdx/cobSuperPipeId/cobLocalPipeId/cobLocalBankId/ioPortId` | `esl/MODEL/Utility/TDaw.cpp:280-400`、`:619-1030` |
| COC | COC 实例、pipe、set、bank、REQ/SNP 通道 | 实例号、`localPipeId`、`localSetId`、`bankId`、`channel` | `esl/MODEL/TOP_DIE/COALESCE_BUFFER/src/CoalesceBuf.cpp:2604-2810` |
| HHA | 协议队列（pipe）、L2Buf 实例、本地 bank、D2D RM bank | `pipeId`、`setId`、`phyBankId`、`rmBankId`、`pipelineId` | `esl/MODEL/MATA/hha_common.cpp:5288+`、`esl/MODEL/MATA/hha_manage_l2_txn.cpp:145-160` |
| L2Buf | L2 实例（按 `/l2BufNum` 去交织）、bank | `m_ramAddr`、`bankId` | `esl/MODEL/L2Buffer/src/TL2Txn.cpp:37-44`、`:108-121`、`L2Buf.csv` |
| L3TAG | CQ（pipeline 到 CQ 的映射）、DRAM 端口、share-mode L3 片 | `cq_id`、DDR port、`bank_id` | `esl/MODEL/L3TAG/src/LLC_core.cpp:22139-22192`、`esl/MODEL/L3TAG/src/LLC_top.cpp:7576-7590` |
| 核（BIU/MTE） | 核内统计口径的交织 / NZ 交织模式 | 不属于跨节点地址映射 | `esl/MODEL/Davinci/davinci_model_v350_supercube/src/model_wrapper/aic/1982_cloud_config.h:95-96`、`.../pem/unit/mte/pem_mte_fixp_uegn.cc:1505` |

### 2.2 实现边界

- 本文只讲**地址到 ID 的映射规则**与可观测口径；各节点的 buffer 结构、时序、credit 在 `01`–`07` 中。
- `02_ha_node.md`、`03_coc_coalesce_buffer.md`、`05_memory_subsystem.md`、`07_l2buffer.md` 中凡涉及“地址如何落到 HHA/COC/bank”的内容，一律以本文为准。
- DAW 决定“去哪个 home HHA”，HHA 内部再决定 L2 bank 与 DMC/DRAM bank，两者是**串行**的两个映射，不能合并成一个 XOR。
- DAW 的 mode 4（IPoly 2-level）还会把“TOP die 上的 COC / 3DIO / ring port”一起算出来；若外部只实现 HHA 映射而自己另选 3DIO 端口，会导致跨 die 流量与模型不一致。
- L3TAG 的 CQ/DRAM 交织只适用于走 L3TAG 的路径（CPU/媒体/IO），**AI Core 路径不经过 L3TAG**，见 `01_buffer_hierarchy.md`。

### 2.3 外部实现方式与集成依赖

**外部实现建议**：

- 把交织实现为**纯函数**：`interleave(pa) -> {haId, haPipId, cob*, ioPortId}` 与 `hha_decode(pa, haId) -> {pipeId, l2BufId, setId, phyBankId}`。所有节点（核、L2、HHA、DRAM）都调用同一份实现，禁止各自复制一份位运算。
- 规则来源固定为配置：`hha_intlv_mode`、`ipoly_bit_config_*`、`interleave_log_size`、`HApartitionNum` 以及各 entry 的端口表（`Cube_DAW_entry` / `HHA` 等）由 `daw.cfg` / `TopologyAndIDMap.cfg` 提供；`hha.conf`、`L2Buf.csv`、`coalesce_buffer.cfg` 提供内部 bank/set 参数。
- 先做**位级等价单测**：对一段地址序列比较外部实现与 `TDaw` 的输出（见 §5.3），再做端到端回归。
- 若外部只替换某一段（例如只替换 HHA），则该段内部映射可自定，但**DAW 产出的 `haId/haPipId` 必须与仓库一致**，否则上层派生的 COC/3DIO 索引会全部错位。

## 3. 对外接口与规则

### 3.1 DAW 接口（V200 交织函数族）

| 函数 | 输入 | 输出 | 说明 |
| --- | --- | --- | --- |
| `getV200InterleaveInfo` | PA | 7 个交织 ID | 按 `m_hhaIntlvMode` 分派（`TDaw.cpp:280-302`） |
| `getV200HaId` / `getV200HaPipeId` | PA | `haId` / `haPipId` | 包装函数（`TDaw.cpp:1027-1041`） |
| `getV200CobRingPortIdx` / `getV200CobSuperPipeId` / `getV200CobLocalPipeId` / `getV200CobLocalBankId` | PA | COC 索引 | 包装函数（`TDaw.cpp:1043-1068`） |
| `getV2003dIoId` | PA 或 `(partitionId, dieId, ioId)` | `ioPortId` | 地址版（`TDaw.cpp:1156-1161`）与查表版（`:1163-1173`） |
| `getV200CobLocalSetId` | PA | COC 本地 set | mode 5 的 XOR 矩阵（`TDaw.cpp:1070-1155`） |
| `getPartitionIdFromHaPortId` / `getCrossDomainHaPartitionId` / `get3DioPortIdxByPartionId` | HA port / partition | partition / 3DIO 索引 | 跨 die（domain）映射（`TDaw.cpp:1232-1276`、`:3740-3765`） |
| `getV200L1p5LocalSetIdRand` / `getV200L1p5LocalPipeIdRand` | PA、容量 | COC set/pipe | 仅 mode 3/6 使用，随机但**按 512B 地址稳定** |

**调用者（仓库事实）**：`SoC_MD.cpp:89`（PV 地址翻译）、`3Dio.cpp:1244,1260`、`CoalesceBuf.cpp:2422,2604-2690`、`AA.cpp:3752`。

### 3.2 全局参数

| 参数 | 位置 | 参考值 | 含义 |
| --- | --- | --- | --- |
| `interleave_log_size` | `parameter_AI_top/TopologyAndIDMap.cfg:174`、`parameter_AI_bottom/TopologyAndIDMap.cfg:176` | 9（512B） | 交织粒度 = `1 << 9` B，PA 右移后参与交织 |
| `hha_intlv_mode` | `parameter_AI_top/daw.cfg:24`、`parameter_AI_bottom/daw.cfg:11` | 4 | 1=121 专用；2=IPoly 1-level；3=random；4=IPoly 2-level |
| `hha_intlv_hash_opt` | `parameter_AI_bottom/daw.cfg:10` | 43 | 仓库仅解析保存（`TDaw.cpp:1642-1645`），**当前代码路径未使用**；外部不要据此实现算法 |
| `hha_intlv_mod_bits` | 两份 `daw.cfg` | 0 | 为 0 时 `getV200InterleaveModValue*` 直接返回置换后地址（`TDaw.cpp:559-565`、`:587-593`） |
| `zhuque_en` | `TDaw.cpp:1421` 默认 true，可由 `daw.cfg` 覆盖 | true | 切换 IPoly 1-level 的置换矩阵与 BA 位宽（`TDaw.cpp:423-460`、`:640`） |
| `cob_intlv_vh_seperate` | 两份 `daw.cfg` | 1 | COC local pipe 由 `ioPortId<<1` 再或上 `symIdDMC & 1`，而非 `symIdBA&3` |
| `HApartitionNum` | 两份 `daw.cfg` | 16 | HA partition 个数，参与 cross-domain 3DIO 选择 |
| `ipoly_bit_config_begin/end` | `parameter_AI_top/daw.cfg:29-50`、`parameter_AI_bottom/daw.cfg:16-37` | 8 行 | mode 4 的 8 输出位 XOR 矩阵；两份配置**当前生效行相同**，但必须各读各的 die 配置（§3.4） |
| `cob_set_id_bit_config_begin/end` | `parameter_AI_top/daw.cfg:55-62` | 6 行（bit0/1/2/4/5/6） | COC set-id（setInterleaveMode 5）的 XOR 矩阵，按 `A = addr>>8`（§3.9） |
| `bank_log_size` / `bank_cnt` | `parameter_AI_bottom/L2Buf.csv` | 6 / 8 | L2Buf bank 粒度 64B、每 L2 8 bank（见 §3.7） |
| `p_pipelineCnt` / `p_dmc_cnt_per_pipe` / `p_dmc_bank_cnt` | `parameter_AI_bottom/hha.conf:342,467,484` | 2 / 1.0 / 2 | HHA 协议队列数、每队列 DMC 通道数、每 DMC bank 数 |
| `p_l2CacheSnpLogSize` | `parameter_AI_bottom/hha.conf:374` | 8 | L2 一致性行 256B |

### 3.3 mode 1（121 专用，旧方案）

`getV200InterleaveInfo` 的 mode 1 分支（`TDaw.cpp:305-388`）：

- `partitionId[4:0]` = 地址三组位异或：`{9,14,19}→bit0`、`{10,15,20}→bit1`、…、`{13,18,23}→bit4`。
- `multiWayIntlv[6:0]` = `((addr >> (17 + memDieBitNum)) & 0x3F) << 1 | ((addr >> 14) & 1)`，再与 MSD 窗口高位 `highAddrResult` 之和 **对 3 取模** 得到 `multiWayIntlv`，商用于 home die 选择。
- `homeMemDieId` = `a[15] ^ a[25] ^ a[30] ^ divThree[0]`；`haPipId` = `a[15+d] ^ a[25+d] ^ a[30+d] ^ divThree[d]`（当前仅取 bit0）。
- `haId = homeMemDieId * (hhaNum - hhaCntPerDie) + multiWayIntlv + partitionId * hhaCntPerDie / (m_partitionNum << 1)`，最后 `% hhaNum`。
- TOP die 上再算 `n3DioIndexId = a[14]^a[24]^a[29]`、`cobLocalPipeId[1:0] = {15,25,30},{16,26,31}`、`cobLocalBankId = a[28]`，并经 `get3DioPortIdxByPartionId` 得到 3DIO/ring port。
- 代码断言 `hhaNum == 96 || hhaNum == 192`（`:341`）。

**外部实现建议**：参考工程不用 mode 1；若外部工程沿用 1981/121 拓扑，必须按上述位表实现，并同样处理 `m_memDieNum` 与 MSD 窗口高位（§3.6），不能只看 `addr` 低位。

### 3.4 mode 4（IPoly 2-level，参考工程使用）

入口 `getV200InterleaveInfoIPoly_level2`（`TDaw.cpp:779-935`）：

1. **线性化 + 512B 切片**：`addr = m_pMsdCtrlMgr->addrLinearize(addr)`，`A = addr >> interleave_log_size`。
2. **每 die 的 HHA 数**：`hhaCntPerDie = hhaNum / memDieNum`；`nWays = hhaAsymNum`（由 `m_hhaNum` 拆出奇数因子得到，188 → 47，`TDaw.cpp:1764-1780`）。
3. **窗口范围**：`sizeMsb` 取 MSD 窗口（`TMsdWindowInfo`），`sizeLsb = sizeMsb - ceil(log2(nWays)) + 1`；`A` 先按 `sizeLsb - interleave_log_size` 截断参与置换（`permute12BitsIPoly_level2` 的 `A & ((1 << sizeLsb_nointlvlog) - 1)`）。
4. **IPoly 置换**：对输出位 0..7 分别做 XOR，矩阵来自 `ipoly_bit_config_*`（`TDaw.cpp:461-558`）。**两份配置文件的布局不同、生效矩阵当前相同**：
   - `parameter_AI_top/daw.cfg:29-50`（生效行）：`0 8 12 13 14 18 21 23` / `1 9 13 14 15 19 22` / `2 8 10 12 13 15 16 18 20 21` / `3 8 9 11 12 16 17 18 19 22 23` / `4 8 9 10 14 17 19 20 21` / `5 9 10 11 15 18 20 21 22` / `6 10 11 12 16 19 21 22 23` / `7 11 12 13 17 20 22 23`。
   - `parameter_AI_bottom/daw.cfg:16-37`（生效行）：8 行与上述逐行相同；文件里另有一段被 `#` 注释掉的 12 行旧矩阵（第一位为旧输出位序号），**不参与解析**，外部不要误用。
   - `daw.cfg` 未写该块时走硬编码兜底（`bit_configs_1`：hhaNum∈{96,192}；`bit_configs_2`：hhaNum∈{92,94,184,188}，`TDaw.cpp:465-520`）。
5. **mod 值**：`modValue = getV200InterleaveModValue_level2(...)`（`TDaw.cpp:587-606`）：`mod_bits==0` 时直接返回置换后地址；否则 `slice = (P & ((1<<sizeLsb)-1)) >> mod_bits`，再加上 `[sizeLsb, sizeMsb]` 的高位拼成 `modValue`。
6. **非对称 ID**：`asymIdGobl = modValue % nWays`，`asymIdHA = asymIdGobl`（2-level 中不再拆 `%3`）。
7. **位字段切片**：按 LSB 依次取 `{homeMemDieId:1(仅 2 die)}、{localSymIdHa:localHASymIdBitNum}、{symIdDMC:DMCBitNum}、{symIdBA:5}`（zhuque 时 4），全部取自**置换后地址**（`TDaw.cpp:820-830`）。`DMCBitNum = log2(DMCNum/hhaNum)`，`BASymIdBitNum = zhuqueEn ? 4 : 5`。
8. **haId**：`localHaId = asymIdHA * (1 << localHASymIdBitNum) + localSymIdHa`，2 die 时再加 `homeMemDieId * hhaCntPerDie`；`haPipId = symIdDMC`。
9. **COC/3DIO**（仅 TOP die）：`partitionId` 由 HA port → `getPartitionIdFromHaPortId(portId, sameDomain)` 得到（跨 die 用 `m_hhaHomeRemoteMap`）；`n3DioIndexId = symIdDMC & 1`；`get3DioPortIdxByPartionId` 得到 `(idx3Dio, ioPortId)`；`cobLocalPipeId = (symIdDMC & 1) | (ioPortId << 1)`（`cob_intlv_vh_seperate=1`）；`cobLocalBankId = (symIdBA >> 2) & 1`；`cobRingPortIdx = cobSuperPipeId * ringPortCntPer3dio + cobLocalPipeId / ringPortCntPer3dio`。
10. 每次调用后 `updateIntlvPerfStats(...)` 统计 5 个 ID 的分布（§5.1）。

**外部实现建议**：

- 这部分是**最高优先级必须逐位对齐**的部分：`permute12BitsIPoly_level2` + `getV200InterleaveModValue_level2` + 位字段顺序 + `asymIdHA`（无 `%3`）。只要一个位不同，`asymIdHA` 就会变化，188 个 HHA 的流量分布整体偏移。
- `sizeLsb` 依赖 MSD 窗口的 `sizeMsb`（§3.6）。外部如果没有 MSD 窗口概念，必须用**同一套地址窗口定义**（`msd.cfg` / `TopologyAndIDMap.cfg` 中的窗口）计算出相同的 `sizeMsb`，否则无法复现。
- `ipoly_bit_config_*` 必须从**对应 die 的 daw.cfg** 读取：TOP die 用 `parameter_AI_top/daw.cfg`；BOTTOM/HHA 侧用 `parameter_AI_bottom/daw.cfg`。二者虽然当前值相同，但注释与配置位置不同，外部不要硬编码。

### 3.5 mode 2（IPoly 1-level）与 mode 3（random）

**mode 2**（`getV200InterleaveInfoIPoly`，`TDaw.cpp:619-777`）：

- 与 mode 4 相同的线性化、`A = addr >> interleave_log_size`、`sizeMsb/sizeLsb`。
- `nWays = hhaAsymNum * 3`；`asymIdGobl = modValue % nWays`，再拆为 `asymIdHA = asymIdGobl / 3`、`asymIdBA = asymIdGobl % 3`。
- `haId` 的拼法与 mode 4 相同；`cobLocalBankId = (symIdBA >> 2) & 1`：zhuque 时 `BASymIdBitNum=4`，`symIdBA>>2` 即 BA 的最高位，bank 取 0/1；非 zhuque（`BASymIdBitNum=5`）时 `symIdBA` 只有 0..23，`>>2` 仍可能产生 1..5，需按源码原样实现，不要写成“恒为 0”。`asymIdBA` 仅作中间量，不进入 `haId`。
- 生效的置换矩阵由 `m_zhuqueEn` 选择（`TDaw.cpp:423-460`）：zhuque=true 一套，否则一套“0o123(5bits)+0o435(8bits)”旧矩阵。
- `hhaNum == 96 || 192` 等相关断言同 mode 1。

**mode 3**（`getV200InterleaveInfoRand`，`TDaw.cpp:936-1029`）：

- 以 `addr >> interleave_log_size` 为 key，在进程内 `map` 里**随机**（`rand()`）分配 `haId∈[0,hhaNum)`、`haPipId∈{0,1}`、`n3DioIndexId∈{0,1}`、`symIdDMC∈{0,1}`、`cobLocalBankId∈{0,1}`，并对同一 512B 地址**保持不变**（`addr_ha/addr_haPip/addr_3dio/addr_cobPipe/addr_cobBank`）。
- 用 `std::mutex mtx` 保护；`cobLocalPipeId = symIdDMC & 1 | (ioPortId<<1)`，`assert(m_cobIntlvVhSeperate)`。
- 该模式仅用于研究负载分布（随机铺开），**不可复现**跨进程结果；外部实现若采用，需明确“随机”是逐地址固定还是全局随机。

**外部实现建议**：mode 2 仅在 121 时代或特殊拓扑复用；mode 3 只作实验；对外交付默认实现 mode 4。

### 3.6 前置归一化：MSD 线性化与窗口

- `addr = m_pMsdCtrlMgr->addrLinearize(addr)`（`TDaw.cpp:634`、`:794`；mode 2/4 都调用）：把 MSD（memory side device）的物理地址按窗口表线性化，使 HHA/DRAM 看到的是连续地址。外部如果使用不同 PA 布局，必须以相同映射产出 `addrLinearize(pa)`。
- `sizeMsb` 来自 `getMsdWindowInfo(orgAddr)->m_sizeMsb`（`TDaw.cpp:645`、`:810`），决定 `sizeLsb`；`mode 4` 的置换只使用窗口内低位。
- `m_memDieNum`（1 或 2，`TDaw.cpp:647`、`:813`）决定 `homeMemDieId` 是否为位字段的一部分；`memDieBitNum = log2(m_memDieNum)` 参与 `localHASymIdBitNum`。
- `m_dieType == AI_TOP_DIE` 时，`hhaNum/hhaAsymNum` 取自 `m_pRepresentBottomDieDaw`（`:781-786`、`:801-807`），即**TOP die 与 BOTTOM die 必须使用同一个 HHA 数与同一份置换矩阵**，否则跨 die 请求会落到不同 home。
- `m_partitionNum` / `HApartitionNum`：跨 die 时 `getPartitionIdFromHaPortId` 通过 `m_hhaHomeRemoteMap` 映射到对端端口，再用 `getPartitionIdFromPortId` 查 `m_portIdToPartitionMap`（`TDaw.cpp:1232-1263`）；`getCrossDomainHaPartitionId` 做奇偶互换（`:1266-1273`）。

**待确认**：`addrLinearize` 的具体窗口表来自 `msd.cfg` 还是 `TopologyAndIDMap.cfg`，以及参考工程中 `sizeMsb` 的实际取值，在本文写作时未从运行日志中取值验证；外部实现必须把这两个文件一并取得（§7 输入清单）。

### 3.7 HHA 内部：协议队列、L2 实例与 bank

**协议队列与 DMC**（仓库事实）：

- `pipeId = currInterAddr % m_pipeCnt`（L2 侧 `TL2Txn::peekAddrBank`，`hha_manage_l2_txn.cpp:149-160`），`m_pipeCnt = p_pipelineCnt = 2`（`hha.conf:342`）。
- `m_dmcCntPerHha = m_pipeCnt * m_dmcCntPerPipe`（`hha_common.cpp:739-740`），参考工程 = 2 个 DMC 通道/HA。
- 同一函数里 bank 选择：`currInterAddr = (((baseAddr >> interleave_log_size) / pipeCnt << interleave_log_size) + (baseAddr & interleaveMask)) >> bank_log_size`（先按 pipe 把 512B 交织位清零再原样拼回，`baseAddr >> 9` 的低位等价于 `baseAddr[8:bank_log_size]`），`currBank = (X ^ X>>1 ^ X>>2 ^ X>>3) & (phyBankCnt / (pipeCnt / directLinkL2Cnt) - 1)`，再按 `pqid % (protocolqCnt / directLinkL2Cnt)` 加上每队列 bank 基址（`hha_manage_l2_txn.cpp:145-160`）。外部实现可直接用 `X = baseAddr >> bank_log_size` 计算，无需先乘除 512。

**mata→L2 交织策略**（仓库事实）：

- `p_mata_to_l2_interleave_strategy`（`hha.conf:375`，参考工程 `0` = Exclusive）：Exclusive 下 L2 地址 = `cachelineId=(wayId*setCntPerL2Buf+setId)` 左移 `(dirCacheLineLogSize+pipeLogCnt)`，再或上 `pqId<<dirCacheLineLogSize` 与 `lineOffset`；Inclusive 下 = `(((getHhaAddr(addr) / l2CntPerHha) << 1) + (hhaId % 2)) << dirCacheLineLogSize` 再加 `lineOffset`（`hha_common.cpp:4460-4485`）。外部实现选择不同策略会改变 L2 set/way 的分布，但功能等价。

**L2Buf bank**（仓库事实）：

- **地址先按 L2 实例去交织**：`m_ramAddr = ((pa >> l2InterleaveLogSize) / l2BufNum << l2InterleaveLogSize) + (pa & l2InterleaveMask)`（`TL2Txn.cpp:37-44`），`l2InterleaveLogSize = interleave_log_size + buffer_multiple_interleave_log_size`（`TL2Config.cpp:27`，参考工程 `9 + 0`），`l2BufNum` 取 `G_L2` entry 的 `devCnt`（参考工程 188，`daw.cfg` 的 `Cube_DAW_entry (G_L2, …, 188, 0x300..0x35f, 0x703xx)`）。即 **PA 在 512B 片内先按 `/188` 分配到 L2 实例，再在实例内算 bank**。
- `bank_interleave_en = true`、`bank_cnt = 8`、`bank_log_size = 6`、`bank_group_cnt = 2`（`parameter_AI_bottom/L2Buf.csv:19-28`），即 8 个 64B bank、分 2 组。
- 打开交织时，`TL2Txn::reset` 用 `bank = (X ^ (X / phyBankCnt)) & phyBankMask` 生成一次请求覆盖的 bank bitmap，`X = m_ramAddr >> bank_log_size`（`TL2Txn.cpp:108-121`）；请求大小跨多个 64B 时按 `startBank..endBank` 全部置位。
- 关闭交织时走纯地址切片：`startBank = (alignAddr >> bank_log_size) & phyBankMask`（`TL2Txn.cpp:65-80`，以及 `:313` 的 TX DAT ROB）。
- L2/HHA 两侧 bank 公式**不同**：L2Buf 是 `X ^ (X / phyBankCnt)`（上面已按 L2 实例去交织的 `m_ramAddr`），HHA `TL2Txn::peekAddrBank` 是 `X ^ X>>1 ^ X>>2 ^ X>>3` 再按协议队列加基址（§3.7）；外部实现不要把二者合并。
- L2Buf 侧 `m_bankInterEn` 由 `TL2Config.cpp:370-373` 解析；HHA 侧同名参数由 `hha_common.cpp:564` 解析，`bank_conflict_en=true`（`L2Buf.csv:30`）与 `bank_intlv_correlate_pq_en=true` 也由 L2Buf 自用，须与 L2 侧一起对齐。

### 3.8 非对称交织与 D2D RM bank

- 开关：`p_forward_intlv_en`、`p_asymmetric_intlv_en`（`hha.conf:488-489`，参考工程都 `false`）；二者互斥（`hha_common.cpp:823`）。
- 打开 `p_asymmetric_intlv_en` 时，用 `p_asymmetric_intlv_strategy`（`XOR`/`DIV`）与 `p_asymmetric_intlv_xor_bit_cnt`、`p_dieid_intlv_start_bit` 计算 D2D RM bank（`THhaCfg::asymIntlvGetRmBankId`，`hha_common.cpp:5288-5360`）：
  - `DIV`：`rmBankId = (addr >> interleave_log_size) % m_pgRmBankCnt`。
  - `XOR`（Hi1982）：按 `m_pgRmBankCnt` 分 96/112/… 多套位表；以 96 为例，`multiWayIntlv = a[14]|a[15]<<1|a[16]<<2|a[17]<<3|a[18]<<4` 再与窗口高位 `%3`，`rmBank[3:0] = {27^20^13, 26^19^12, 25^18^11, 24^17^10}`，`domain = a[23]^a[16]^a[9]`，`rmBankId = domain * (pgRmBankCnt/domainCnt) + multiWayIntlv<<4 + rmBankIntlv`。
- 逻辑 bank → 物理 (mata, pipe, DMC 通道, bank) 的映射由 `asymIntlvInitWtoBubble` 建立：按 `p_pg_mataId_list` / `p_pg_mataId_rm_bank_cnt_list` 顺序填充，切成若干 free slot 后依次分配（`hha_common.cpp:4926-5050`）。
- 请求下行时携带 `m_pFwdingInfo`（`hha_common.h:4618`；`hha_core.cpp:5050`、`sdmaa.cpp:3314`），下游必须按该信息回到同一 bank，而不是重新 hash。

**外部实现建议**：参考工程关闭了非对称交织，外部第一版可以先不实现；但只要开启，就必须同时复刻“逻辑→物理 bank 表”与“请求携带 fwding 信息”两条，否则同地址的读写在 HOME/REMOTE 两侧会落到不同 bank，导致一致性语义的伪错序。

### 3.9 COC 内部交织

COC 的实例选择来自 DAW（`cobSuperPipeId` 对应 COC 实例、`cobRingPortIdx` 对应 ring port），进入 COC 后再算本地 pipe/set/bank（`CoalesceBuf.cpp:2604-2810`）：

| 项 | 规则（仓库事实） | 配置 |
| --- | --- | --- |
| `localPipeId` | mode 0：**直接调 DAW** 的 `getV200CobLocalPipeId(addr)`（mode 4 下 = `symIdDMC` 的最低位再或上 `(ioPortId << 1)`，即 IO 端口决定高位）；mode 1/2/3/4：地址位 XOR 再或上 `ioPortId<<1`；mode 5：`(addr >> interleaveLogSize) & 1` 再或上 `ioPortId<<1`；mode 6：`getV200L1p5LocalPipeIdRand(addr, m_totalPipeCnt/2)` 再或上 `ioPortId<<1` | `p_pipe_interleave_mode`（参考工程 0） |
| `localSetId` | mode 0：`setIdBit` 从 `setStartBit = interleaveLogSize + coalesceBufLogCnt + localPipeLogCnt` 起，每个 `setIdBit` 再做 `xorLoopCnt` 次、`xorStride=localSetLogCnt` 的地址位 XOR（**保证同 512B 片内同一 set**）；mode 1/2：固定 XOR 表；mode 3：随机；mode 4：`(addr >> (interleaveLogSize+1)) & (2^localSetLogCnt-1)`；mode 5（参考工程）：DAW `getV200CobLocalSetId` | `p_set_interleave_mode`（参考工程 5）、`p_xor_interleave_loop_cnt=3`、`p_interleave_size=512`、`p_local_set_cnt=64`（⇒6 bit） |
| `bankId` | `setId & 0x1`（`getCoalesceBufferBankId`，`CoalesceBuf.cpp:2678-2683`） | `p_cache_bank_num_per_pipe=2` |
| `channel` | `p_top_use_snp_channel_for_req=true` 时，`addr[channelBit] ^ addr[channelBit+stride] ^ ...`（`xorLoopCnt` 次，stride=`coalesceBufLogCnt+localPipeLogCnt`）；否则固定 0 | `p_channel_interleave_bit=10`（`coalesce_buffer.cfg:7,48`） |
| 3DIO 端口 | `getV2003dIoId(addr)` 或 `getV2003dIoId(haPartitionId, srcDie, cobId)` | — |

参考工程的推导链（`coalesce_buffer.cfg:17,45,51,52`，`daw.cfg` 的 `Cube_DAW_entry (COALESCE_BUFFER, …, 8, 0x40..0x4f)`）：

- `coalesceBufNum = 8` ⇒ `coalesceBufLogCnt = 3`；`p_local_pipeline_cnt = 4` ⇒ `localPipeLogCnt = 2`；`p_cacheline_size = 256` ⇒ `cachelineLogSize = 8`。
- 因此 `setStartBit = 9 + 3 + 2 = 14`，默认 channel XOR 的 stride = 5，即 `channel = a[10]^a[15]^a[20]`。
- `localSetId` 只取 `addr[19:14]` 起的位，同一 512B 片内**不会**散到不同 set（这是 COC 合并前提），外部实现的 set 选择必须保持这一性质。

**关键点：DAW 的 `cobLocalBankId` ≠ COC 的 `bankId`**。mode 4 下 DAW 给出 `cobLocalBankId = (symIdBA>>2)&1`（bank 组，仅 TOP die 计算），而 COC 内部 `bankId = localSetId & 0x1`（`setIdBit0`，即 `cob_set_id_bit_config` 第 0 行 XOR）。二者用于不同层次，外部若用同一个值，COC 的 bank 调度会与模型不同。

**`getV200CobLocalSetId` 的矩阵按“行号 = 输出 bit”解释**（`TDaw.cpp:1093-1153`）：参考工程 `cob_set_id_bit_config` 的 6 行依次是 **bit0、bit1、bit2、bit4、bit5、bit6**（注意没有 bit3）；`bit3` 在 DAW 函数里保持 0，且不参与 COC 的 bankId。外部实现必须保留实际行号，不要压缩成 0..5 连续位，否则 `setId` 与 `bankId` 都错。

**`cobLocalPipeId` 的计数问题（仓库现状）**：COC 有 `p_local_pipeline_cnt = 4`（`localPipeId < 4`），但 DAW 的 `cobLocalPipeId` 编码是 `(symIdDMC & 1) | (ioPortId << 1)`；参考工程 `get3DioPortIdxByPartionId` 的 `io_port_idx` 若为 1，`cobLocalPipeId = 2|1 = 3`，若为 2 则得到 5，`CoalesceBuf::getCoalesceBufferPipeId` 末尾的 `assert(localPipeId < m_totalPipeCnt)` 会失败。仓库现有 `log/IntlvLog` 中 COC 相关计数为 0，说明样例负载没有触发该路径，**`io_port_idx` 的实际取值与 RTL 语义 to be confirmed**；外部实现应在导入阶段范围内校验并显式报错，不要静默截断。

**外部实现建议**：COC 的 `localPipeId`/`localSetId` 决定聚合与命中分布。参考工程 `pipe=0`、`set=5`，即“super pipe（COC 实例）与 local pipe 高位由 DAW 决定，local pipe 最低位来自 `symIdDMC`，set 用 DAW 的 6 行矩阵”——外部若只实现 DAW 而 COC 内部用自己的一套 hash，则同一 COC 内的冲突/合并分布与模型不一致（带宽与占用会不同）。

### 3.10 L3TAG：CQ、DRAM 端口与 share-mode

**范围限定（仓库事实）**：`LLC_core::ProcAddrDAW_REQ` 中整段 HHA/DDR 交织代码被 `#if 0 … #endif` 包住（`LLC_core.cpp:6284`、`:6460-6461`），实际生效的是 `tgt_id = top->soc_tgt_decode(addr, top->p_node_id)`（`LLC_core.cpp:6462-6464`），最终落到 `TDaw::getTgtPort()`（`AscendDieProxy.cpp:52-65`，`m_isForceHome=true`）。因此：

- **实际生效**：PQ→CQ 选择、`HHA_host` entry 的 DAW 交织、share-mode 的 L3 片选择。
- **代码存在但未生效**：`l3t_old_intlv_en` / `snc_intlv_en` / 默认 XOR 三支，以及其后的 die 间交织；外部实现 AI Core / 默认 DAW 路径时**不要**再加这一层。
- **`l3t2ddr_intlv_en=true` 的作用**：仅作为上述死代码分支的开关，在参考工程配置下不起作用（因此不会在 DAW 之外再切一次 DDR 通道）。

- **PQ→CQ**（`LLC_core::SelectCQ`，`LLC_core.cpp:22139-22192`）：`l3t_pq2cq_intlv=true`、`l3t_pq2cq_intlv_mode=1`（`l3tag_common.csv:128-129`）时，`cq_id = {偶位全 XOR, 奇位全 XOR}`：偶位从 `LLCACHE_OFFSET_MASK_BITS`（128B 行 ⇒ 7）起、奇位从 8 起，交替取位到 `LLCACHE_CHISLAVE_ADDR_BITS-1`（48-1）。
  - mode 0：`L3_index_hash=false`（`l3tag_common.csv:119-120`）时 `cq_id = addr[8:7]`；若 `L3_index_hash=true` 且 `op∈{27,28}`，则 `cq_id = {addr[7], addr[8]^addr[18]}`。
  - `l3t_pq2cq_intlv=false`：按队列深度动态选择，不做地址交织。
- **`HHA_host` entry**（`TDaw.cpp:3227-3240`，实际生效）：`hha_intlv = a[9]^a[15]^a[21]^a[27]` 写 `tgt_id[0]`；`ddr_intlv = a[8]^a[14]^a[20]^a[26]`，`tgt_id += ddr_intlv * 2`。与注释里引用的 `L3T_HHA_INTLV`/`L3T_DDR_INTLV` 宏一致（`LLC_common.h:267-268`）。
- **死代码分支（仅作参考，外部不要实现）**（`LLC_core.cpp:6295-6458`）：
  - `p_l3t_old_intlv_en`：`hha_intlv = a[9]`、`ddr_intlv = a[8]`（`L3T_HHA_OLD_INTLV`/`L3T_DDR_OLD_INTLV`）。
  - `p_snc_intlv_en`：按 L3 节点号（40C/48C/56C 模式）选近端 DDR，不看地址。
  - 否则：`hha_intlv = XOR(a[10], a[14])`、`ddr_intlv = XOR(a[9], a[13])`（默认 `bit_st/bit_ofst/bit_num = 10/4/2`、`9/4/2`，`LLC_top.cpp:449-456`）；`soc_hha_intlv_*` / `soc_ddr_intlv_*` 的读取被 `#if 0` 关闭（`LLC_top.cpp:3535-3545`），配置文件里的这些键不生效。
- **share-mode L3 片**：`LLC_top::shareHomeL3ID` 调 `addr_interleave::rtl_interleave(addr, p_share_intlv_bit)` 得 `bank_id`（`LLC_top.cpp:7576-7590`）。参考工程 `share_mode_en=false`（`l3tag_common.csv:168`），因此**当前不生效**；若开启，需要 `p_share_intlv_bit=9`（`LLC_top.cpp:396`）、`p_share_intlv_all=false`，且 `rtl_interleave` 的 `m_bank_cnt` 决定走哪一路：`0` 时把 2..11way 全算一遍再返回（只记统计，实际 `bank` 恒为 0），`1` 时直接返回 0，`2..11` 才按 `inter_*way` 得 bank（`addr_interleave.cpp:103-148`）。其中 5way/6way 是特殊位组合，不是取模；`bank_id >= p_die_l3t_num` 直接 assert。

**外部实现建议**：AI Core 流量不经过 L3TAG；外部复刻 LLM 场景时可以按 `07_topology_node_tradeoff.md` §5 把 L3TAG 放在“非主路径”。只要保留 L3TAG，就必须实现 `SelectCQ` 与 `HHA_host` 两条（它们真的生效），`pq2cq_intlv_mode` 取 `l3tag_common.csv` 而不是默认值；HHA/DDR 三支死代码与 share-mode 只有在外部确实要复现 RTL 侧分支时才实现，并需先确认 RTL 是否与仓库 `#if 0` 一致（§6 待确认）。`l3t2ddr_intlv_en` 在仓库中**不能**单独决定 DDR 通道交织。

### 3.11 核内 BIU / MTE 口径

- `[BIU] intlv_granularity = 0`、`scramble_granularity = 0`（`etc/davidV200_cloud_config.toml:425-426`，注释含义：0=disable、1=128B、2=256B、3=512B、4=1024B），在核模型默认配置表中登记为 0（`1982_cloud_config.h:95-96`）；仓库中**没有找到**在核内继续使用这两个键的代码路径，属于“登记的配置项”。
- `[MTE] interleave_mode_256B_en = true`（`davidV200_cloud_config.toml:994`）被 MTE 读取为 `isa_para->interleave_mode_256B_en_`（`mte_pv.h:548`），只影响 NZ/ND 搬运的 256B 交织模式，**不改变 PA 到 HHA 的映射**。
- `[BIU] standard_axi=0`、`biu_port_width=64`（BIU 为 ICT 风格），核发出的请求以 `BIU_AICore_req_t` 形式进入 `TEslIntf`，不携带交织信息；交织全部发生在下游（见 `06_aicore.md` §3.2、§5.1）。

**待确认**：`intlv_granularity` / `scramble_granularity` 是否有未入仓库的核内实现（RTL 侧可能使用），外部实现应以“核内不做地址交织”为前提，并在交接时确认。

## 4. 内部结构与关键处理流程

### 4.1 一次读请求的完整片段

```text
1. 核/IO 发出 PA（或 VA→SMMU→PA）
2. SMMU 按 512B 把请求切成数据 flit（TPktGen.cpp:1433-1457）：`bus_size_inLogReqSize = log2(512B / flit 宽度)`，片内 flit 的 `flit_ccid` 只取本片偏移（不改变 PA）
3. DAW::getV200InterleaveInfo(pa)
   ├─ mode 4: addrLinearize → IPoly_2level → modValue → asymIdHA → 位字段切片 → haId/haPipId
   └─ TOP die: partitionId → 3DIO (idx3Dio, ioPortId) → cobSuperPipeId/cobLocalPipeId/cobLocalBankId/cobRingPortIdx
4. COC(实例=cobSuperPipeId, ringPort=cobRingPortIdx)：
   localPipe = f(pa, ioPortId)；localSet = g(pa)；bank = localSet & 1；channel = h(pa)
5. Ring → 3DIO → BOTTOM Ring → HHA(haId, haPipId)
6. HHA: pipeId = (pa>>9) % pipeCnt；L2 实例 = mata→L2 策略 + L2Buf 内部 /l2BufNum 去交织；bank = (X ^ X>>1 ^ X>>2 ^ X>>3) & 7
7. DMC 通道 = pipeId（参考工程 1:1）；DRAM bank 由 HBM 控制器按通道内地址映射
```

### 4.2 外部实现落点

| 环节 | 外部实现接口 | 建议数据结构 |
| --- | --- | --- |
| 地址归一化 | `uint64_t linearize(uint64_t pa)` | 窗口表（start/end/sizeMsb）数组 |
| DAW | `DawResult decode(uint64_t pa)` | 预编译的 8×N 位矩阵（`uint64_t mask[8]`） |
| COC | `CocResult decodeCoc(uint64_t pa, uint32_t ioPortId)` | 6 行 set 矩阵、XOR 参数 |
| HHA | `HhaResult decodeHha(uint64_t pa, uint32_t haId)` | pipe 数、bank mask、D2D 表（可选） |
| L3TAG | `CqResult selectCq(uint64_t pa)` | 2 个奇偶 XOR 掩码 |

**外部实现建议**：把每个矩阵转成 `mask[输出位] = 参与异或的输入位掩码`，实现为 `bit = parity(A & mask[i])`（一次 `__builtin_parityll`），既快又不易写错；但要保留“输入位索引”为配置原文（便于与 `daw.cfg` 对比）。

### 4.3 初始化与配置校验

- `TDaw::readCfgFile` 逐行解析，`#` 之后为注释；`ipoly_bit_config_begin/end` 与 `cob_set_id_bit_config_begin/end` 为块（`TDaw.cpp:1550-1600`）。
- `m_hhaIntlvAsymNum` 由 `HHA` entry 的 `devCnt` 平凡因子拆分（`TDaw.cpp:1764-1780`），`m_hhaIntlvSymBitNum` 为其 2 的幂次数；2 domain 时再减 1。
- 外部实现建议启动时校验：矩阵行数 = 输出位数；每行输入位 < `sizeLsb`；`hhaNum` 与矩阵版本匹配（96/192 vs 92/94/184/188）；`cob_set_id_bit_config` 保留实际行号（参考工程 0/1/2/4/5/6）；`interleave_log_size` 与 SMMU/BIU/L2Buf 一致。

### 4.4 异常与边界处理

- mode 4 的硬编码兜底只支持 `hhaNum ∈ {96,192}` 或 `{92,94,184,188}`，其它值直接 `assert(0 && "PG config is not applicable")`（`TDaw.cpp:512-518`）；配置了 `ipoly_bit_config_*` 时不受此限。
- `getV200CobLocalSetId` 兜底只支持 188/192（`TDaw.cpp:1098-1122`）。
- `getV2003dIoId(partitionId, dieId, ioId)` 查不到时返回 `uint32_t(-1)`（`TDaw.cpp:1163-1173`），调用方若直接当索引会越界；外部实现必须显式报错。
- `addrLinearize` / `getMsdWindowInfo` 对窗口外地址的行为未在本文验证（待确认）；外部实现应对未映射地址返回明确错误而不是回绕。
- mode 3 的随机表是**静态 map**（`TDaw.cpp:20-32`），多线程访问有 `mtx` 保护；外部若多线程实现，需与模型一致地按 512B 地址加锁或在启动时一次性生成。

## 5. 性能对齐方案

### 5.1 关键指标

| 指标 | 定义 | 理想值 | 依据 |
| --- | --- | --- | --- |
| `haId` 分布 | 每个 HHA 收到的 512B 片数 | 均匀（CV→0） | `IntlvPerf` 日志 |
| `haPipId` 分布 | 每个 HHA 内 2 个 DMC/pipe 的片数 | 1:1 | 同上 |
| `cobLocalPipeId` 分布 | DAW 选出的 3DIO / `symIdDMC` 组合（COC 内部 4 个 local pipe） | 按 IO 端口数 × 2 均匀 | 同上 |
| `cobLocalBankId` 分布 | DAW 的 `(symIdBA>>2)&1`（bank 组） | 1:1 | 同上 |
| COC `localSetId` / `bankId` 分布 | `setId & 0x1` 等 | set 均匀、bank 1:1 | 仓库 `IntlvPerf` 只统计 `cobLocalBankId`，COC 侧需外部额外输出 |
| `ioPortId` 分布 | 每条 3DIO 端口的片数 | 均匀（按端口数） | 同上 |
| 通道/bank 倾斜 | HBM 各通道统计 | 与地址序列的理论分布一致 | `log/HBMCLog` |

### 5.2 对齐依据与对比对象

- **地面真值**：仓库 `TDaw` 对同一地址序列的输出；`IntlvPerf` 日志（`log/IntlvLog/Topdie_*_intlv_state.txt`、`Botdie_*_intlv_state.txt`）。
- **对比对象**：外部实现的 `decode()` 输出序列 vs 仓库 `getV200InterleaveInfo()` 输出序列（逐条相等）；外部运行的 `IntlvPerf` 统计（若外部也输出）vs 模型统计（同 workload 下分布形状一致）。
- **不可比项**：绝对周期数、具体 flit 数——交织只决定“去哪”，不决定“多快”；性能差异来自分布是否均匀，而不是映射函数本身。

### 5.3 验证方法

1. **位级等价（必做）**：用 `qtest` 或 host 单测，对覆盖以下模式的地址序列逐条比较：
   - 每个 512B 片首地址（`base + i*512`），以及片内非对齐地址（验证“片内 ID 不变”）；
   - 跨 `sizeLsb` 边界、跨 2MB/1GB 边界、跨 die 窗口边界（用 `INTLV_SCREENPRINT` 打印出的 `sizeMsb/sizeLsb` 确认实际窗口）；
   - HBM 窗口内大量随机地址（10^6 条）。
   比较 `haId/haPipId/cobRingPortIdx/cobSuperPipeId/cobLocalPipeId/cobLocalBankId/ioPortId` 7 元组；要求 100% 相等。测试程序必须链接 `TDaw` 源码而非重写公式，否则比的是“两份实现是否同样写错”。
2. **模式覆盖**：mode 4（参考工程）、mode 2、mode 1（121）、mode 3（仅自测一致性）；mode 3 的随机表在“同进程内同地址稳定”上比较。
3. **跨 die 路径**：构造 TOP die 访问 BOTTOM HHA（`m_memDieNum=2`）的地址，验证 `homeMemDieId`、`partitionId` 跨 `m_hhaHomeRemoteMap` 后得到的 `ioPortId` 与 DAW 一致。
4. **端到端回归**：在 `case/mbtest_af01_nz_req256_stride512_tsize64512_rd903168_wr903168_loop1_atomic0` 上跑完整 kernel（`06_aicore.md` §5.3 第 6 条），比较 `IntlvPerf` 的 `[Balance Summary]` 中 `haId` 的 `cv` 与 `imbalance`：外部实现应与模型在同一量级（例如 cv 差异 < 5%），否则说明映射或步进不一致。
5. **短期冒烟**：`LD_LIBRARY_PATH=$PWD/../lib ./sim 50` 后检查 `log/IntlvLog/*_intlv_state.txt` 是否生成、`totalCalls` 是否等于访问片数（若外部实现了该日志）。

## 6. 实现风险、待确认问题与假设

### 风险

- **矩阵版本混用**：TOP/BOTTOM 的 `ipoly_bit_config_*` 是两份独立配置；若外部只读一份、或把注释中的 12 行旧矩阵误当生效配置（`parameter_AI_*/daw.cfg` 中被 `#` 注释的那组），会导致 home HHA 分布整体偏移。
- **`hha_intlv_hash_opt` 误用**：该参数在仓库中只解析不参与计算（`TDaw.cpp:1642-1645`），外部若按“hash 选项 43”自创算法，会与模型不一致。
- **`sizeLsb` 依赖 MSD 窗口**：忽略 `addrLinearize` / `sizeMsb` 的实现，在窗口边界附近会算错 `asymIdHA`，而窗口中心可能碰巧一致，掩盖问题。
- **mode 1 vs mode 4 混淆**：两者 `multiWayIntlv` 差异巨大（mode 1 有 `%3`、mode 4 无），`haId` 公式也不同；外部按拓扑年代选错 mode，表现为 HHA 负载严重倾斜。
- **COC 内部映射自创**：只对齐 DAW 而 COC 用另一套 hash，单核功能正常、多核合并与带宽与模型不一致。
- **非对称交织只实现一半**：开启 `p_asymmetric_intlv_en` 却未实现 fwding 信息回传，HOME/REMOTE bank 不一致。
- **L3TAG 被误算进 AI 路径**：AI Core 不经过 L3TAG；若外部把 `l3t2ddr_intlv_en` 的逻辑套到 AIC 流量上，会多出一层本不存在的通道交织。
- **多线程随机模式**：mode 3 的静态 map + `rand()` 在多线程/多进程中不可复现；外部若以此为基线做性能对比，结论不可重复。
- **把 DAW 的 `cobLocalBankId` 当成 COC 的 bank**：二者定义不同（§3.9），会让 COC 内部 bank 调度与模型不一致。
- **把 L3TAG 死代码当成生效逻辑**：`LLC_core.cpp:6284-6461` 整段在 `#if 0` 内，实际只走 DAW；外部照抄会让 DDR 端口多一层交织。
- **忽略 L2 实例去交织**：L2Buf 先按 `/l2BufNum` 去交织再算 bank（§3.7），只实现 bank 公式会得到不同的 L2 实例与 bank 组合。

### 待确认

- **`hha_intlv_hash_opt` 的语义**：仓库只读取不使用；它与 RTL 的 XOR 选项是否对应、43 具体代表哪几组位，**to be confirmed**。
- **`intlv_granularity` / `scramble_granularity`**：核配置表中有键（`1982_cloud_config.h:95-96`），但仓库未找到使用处；RTL 侧是否存在对应交织 **to be confirmed**。
- **`addrLinearize` 与 `sizeMsb`**：窗口表来源（`msd.cfg` vs `TopologyAndIDMap.cfg`）与参考工程实际取值 **to be confirmed**（需读取运行时日志或 `TMsdWindowInfo` 初始化）。
- **L3TAG 的 HHA/DDR 交织参数是否会被芯片侧覆盖**：`soc_hha_intlv_*` / `soc_ddr_intlv_*` 的读取被 `#if 0` 关闭（`LLC_top.cpp:3535-3545`），因此当前实现固定用默认值；RTL 是否使用其它参数 **to be confirmed**。
- **`p_share_intlv_bit` / `rtl_interleave` 的 bank 数**：参考工程 `share_mode_en=false`，`l3tag_common.csv` 也未见 share intlv 相关键，`LLC_top.cpp:396` 默认 9 与 `addr_interleave::m_bank_cnt` 的配置来源 **to be confirmed**。
- **COC `cobLocalPipeId` 范围**：`io_port_idx>=2` 时 DAW 输出会 ≥4，而 COC 断言 `< p_local_pipeline_cnt(=4)`；RTL/参考工程是否存在该取值 **to be confirmed**（§3.9）。
- **L3TAG 死代码与 RTL**：仓库把 HHA/DDR 交织整段 `#if 0` 掉，RTL 是否同样只走 DAW **to be confirmed**。
- **mode 1 的适用性**：注释为 “1 for 121”，DV200 参考工程未使用；外部若需复现 121 拓扑，需单独获取 121 的 `daw.cfg`。

### 假设

- 参考工程 `interleave_log_size=9`（512B）且不含 `ipoly_bit_config_*` 之外的运行时覆盖。
- `m_memDieNum` 在 12top/2bot 导出中为 2（`homeMemDieId` 参与位字段）；单 bottom die 导出时按 1 处理。
- 外部实现的地址空间与参考工程相同（同 PA 布局、同 `chip_addr_offset`），否则所有位级比较都需先做地址变换。

## 7. 源码 / 配置索引

- DAW：`esl/MODEL/Utility/TDaw.cpp`（`getV200InterleaveInfo` 280-400、`permute12BitsIPoly` 418-460、`permute12BitsIPoly_level2` 461-558、`getV200InterleaveModValue*` 559-606、`getV200InterleaveInfoIPoly` 619-777、`getV200InterleaveInfoIPoly_level2` 779-935、`getV200InterleaveInfoRand` 936-1029、包装函数 1027-1068、`getV200CobLocalSetId` 1070-1155、`getV2003dIoId` 1156-1173、`getV200L1p5*Rand` 1204-1230、`getPartitionIdFromHaPortId` 1232-1276、HHA entry 解析 1760-1790、`HHA_host` 3228-3238、`get3DioPortIdxByPartionId` 3740-3765、`initIntlvPerfLogger`/`updateIntlvPerfStats`/打印 4518-4806）
- DAW 头：`esl/MODEL/Utility/TDaw.h++`（439/485-512/523-534/567-569）
- 配置：`esl/TOP/top_Davinci/export_dv200_12top_2bot/parameter_AI_top/daw.cfg`、`parameter_AI_bottom/daw.cfg`、`parameter_AI_top/TopologyAndIDMap.cfg:174`、`parameter_AI_bottom/TopologyAndIDMap.cfg:176`、`parameter_base/msd.cfg`
- COC：`esl/MODEL/TOP_DIE/COALESCE_BUFFER/src/CoalesceBuf.cpp`（2621-2810）、`src/CoalesceBufConfig.cpp:113-114`；`parameter_AI_top/coalesce_buffer.cfg:46-56`
- HHA：`esl/MODEL/MATA/hha_common.cpp`（739-740、823、4460-4485、4926-5050、5288-5360）、`hha_common.h`（1419、1545-1557、4618、5401-5430）、`hha_manage_l2_txn.cpp:145-160`、`hha_core.cpp:5050`、`parameter_AI_bottom/hha.conf:342,374,375,467,484,488-492`
- L2Buf：`esl/MODEL/L2Buffer/src/TL2Config.cpp:27,195,347-383`、`esl/MODEL/L2Buffer/src/TL2Txn.cpp:37-80,108-121,313`、`parameter_AI_bottom/L2Buf.csv:19-30`
- L3TAG：`esl/MODEL/L3TAG/src/LLC_core.cpp:22139-22192,6290-6420`、`esl/MODEL/L3TAG/src/LLC_top.cpp:335,359,449-456,1142,3392,3466,3499-3500,3535-3545,7576-7590`、`esl/MODEL/L3TAG/include/LLC_common.h:184-207,265-268`、`parameter_AI_bottom/l3tag_common.csv:128-129,155`
- AddrIntlv：`esl/MODEL/AddrIntlv/src/addr_interleave.cpp:103-148`、`include/addr_interleave.h:26-40`
- 核：`esl/TOP/top_Davinci/export_dv200_12top_2bot/etc/davidV200_cloud_config.toml:425-426,994`、`esl/MODEL/Davinci/davinci_model_v350_supercube/src/model_wrapper/aic/1982_cloud_config.h:95-96`、`.../pem/unit/mte/mte_pv.h:548`
- 运行日志：`log/IntlvLog/Topdie_<rank>_<chip>_<die>_intlv_state.txt`、`Botdie_<rank>_<chip>_<die>_intlv_state.txt`（由 `SoC.cpp:703-710` 初始化，`log_config.toml` 的 `[[Config]] name='IntlvPerf'` 控制路径与间隔，`parameter_base/log_config.toml:166-176`）
