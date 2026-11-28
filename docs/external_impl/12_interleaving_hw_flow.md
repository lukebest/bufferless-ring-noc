# 12 Interleaving 硬件执行流程与算法（12top_2bot）

> 本文回答四个问题：**谁在交织、有多少个、分布在哪、每拍按什么顺序算**。
> 地址公式的逐位定义见 `09_interleaving.md`；本文侧重硬件模块划分、实例数量与执行流程，二者互补。
>
> 依据：`soc_md.cfg`、`parameter_AI_{top,bottom}/daw.cfg`、`parameter_AI_top/coalesce_buffer.cfg`、
> `parameter_AI_bottom/{TopologyAndIDMap.cfg,hha.conf,L2Buf.csv}`、`parameter_base/{msd.cfg,public.ini}`、
> `esl/MODEL/Utility/{TMsd.cpp,TDaw.cpp}`、`esl/MODEL/TOP_DIE/COALESCE_BUFFER/`、
> `esl/MODEL/MATA/`、`esl/MODEL/L2Buffer/`、`esl/MODEL/HBM_121/`、`esl/MODEL/SoC_MP_1982/`。

## 0. 结论速览

12top_2bot 的 interleaving 不是“一个集中式交织器”，而是**请求侧 + 存储侧、四级流水**的分布式地址译码：

| 层级 | 做什么 | 主要硬件 | 12top_2bot 数量 |
| --- | --- | --- | --- |
| L0 | 1 TB 窗口线性化（MSD） | 每 die 的 MSD 译码逻辑 | 14 个 die 级译码器（12 top + 2 bottom） |
| L1 | 512 B 粒度 IPoly，选 HHA / DMC / memory die | 每 die 的 DAW 译码逻辑；top 侧在 AIC 的 SMMU/CHI 适配器选路，bottom 侧在 HHA 入口校验 | 14 个 DAW 配置/译码对象；译码调用点在 120 个 AIC 的 SMMU/CHI 适配器、96 个 COC、188 个 HHA |
| L2 | top 侧 partition → 3DIO → COC pipe/set/bank/channel | COC 内的 decoder | **96 个 COC**（8 × 12 top die） |
| L3 | bottom 侧 L2 slice/set、L2Buf bank、DMC 二级 BA/bank | HHA、L2Buf、HBMC/DMC | **188 HHA + 188 L2Buf + 188 HBMC（376 DMC 通道）** |

关键数字：

- **top die 12 个**（die1–die6、die8–die13），**bottom die 2 个**（die0、die7）；
- **COC 96 个**（8/top die）；
- **HHA 188 个**（94/bottom die）；
- **L2Buf 188 个**（1/HHA，8 bank/个）；
- **HBMC 188 个**（1/HHA），每个 2 个 DMC 通道，共 **376 个 DMC 通道**；
- **3DIO 链路 96 条**（8/top die、48/bottom die），只执行 DAW 选出的链路，不计算结果；
- **L2 slice 564 个逻辑片**（3/HHA），**L2Buf bank 1504 个**（188 × 8）。

## 1. 两段式交织模型

### 1.1 第一段：全局交织（决定“去哪个 HHA / 哪个 DMC”）

输入是物理地址 PA。MSD 先把 PA 映射到某个 1 TB 窗口内的线性偏移，DAW 再以 **512 B** 为粒度做 IPoly 置换，从置换结果中拆出：

- `homeMemDie`：home 内存在哪颗 bottom die（0/1）；
- `localSymIdHa`：die 内 HHA 对称位；
- `symIdDMC`：HHA 内 DMC 选择位；
- `symIdBA`：HHA/DMC 内 bank-address 对称位；
- 由这些字段再算出全局 `haId`、`dmcChannel`、以及 top 侧 COC/3DIO 选择。

第一段是**真正决定容量与带宽分布**的交织，公式集中在 `TDaw::getV200InterleaveInfoIPoly_level2()`。

### 1.2 第二段：局部交织（决定“进哪个 COC pipe/set、哪个 L2 slice/set、哪个 L2Buf bank、哪个 DRAM BA”）

- COC：`pipe` / `set` / `bank` / `REQ-SNP channel` / `ring port`；
- HHA：L2 `slice` / `set` / `way`；
- L2Buf：8 个 bank 的选择；
- DMC：通道内部的二级 BA/bank 置换（`ZHUQUE_BA_MODE=48`）。

第二段不改变 `haId`，只在第一段选中的 HHA/DMC 内部做并行度打散。

## 2. 硬件模块清单与实例数量

### 2.1 计数口径

ESL 模型里有两种“数量”容易混淆：

1. **配置/译码对象数量**：`TDaw` 在 `SoC_MD` 里每个 die `new` 一次，14 个 die 就是 14 个 `TDaw`；每个 `TDaw` 被本 die 所有模块通过 `TSocCfg::m_pDaw` 共享。
2. **物理执行单元数量**：真正每个请求都要做地址译码的硬件是 96 个 COC、188 个 HHA、188 个 L2Buf、376 个 DMC 通道。RTL 中不存在“14 个集中式交织器”，`TDaw` 是模型对**每 die 一份的 DAW 译码逻辑 + 配置表**的抽象。

因此下文同时给出两种口径，并在表格中注明。

### 2.2 总表

| 硬件模块 | 类/实现 | 12top_2bot 实例数 | 分布 | 交织职责 |
| --- | --- | --- | --- | --- |
| MSD 窗口译码 | `MSD_MODEL_SIM::TMsdCtrlMgr` | 14 个 die 级功能实例（TDaw 与 TSocCfg 各 new 一份，共 28 个对象；TDaw 副本供 DAW，TSocCfg 副本供 HHA） | 每 die 一份 | 3 个 MSD 窗口匹配，PA → 窗口内线性偏移；提供 `sizeMsb`（`sizeLsb` 由 DAW/HHA 按 `nWays` 计算） |
| DAW 一级交织 | `TDaw` | 14 个配置/译码对象（12 top + 2 bottom） | 每 die 一份，模块共享；译码调用点：120 个 AIC 的 SMMU/CHI、96 个 COC、188 个 HHA | IPoly 置换、`haId`/`haPipId`/`symIdBA`、top 侧 partition/3DIO/COC 字段 |
| COC | `CHI_COALESCE_BUFFER::TCoalesceBuf` + `TCoalesceBufDecoder` | **96**（8/top die） | die1–6、die8–13 | local pipe、local set、local bank、REQ/SNP channel、3DIO port；合并/锁表 |
| 3DIO | `CHI_3DIO::T3Dio` | **96 个 T3Dio（96 条链路）**（12 top × 8 = 96 个 top 端点；2 bottom × 48 = 96 个 bottom 端点；一一配对） | 12 top × 8 = 96 个 top 端点；2 bottom × 48 = 96 个 bottom 端点 | 只按 DAW 输出的 `(local3dio, ioPort)` 选路，不做算术交织 |
| HHA | `HHA_MODEL_SIM::hha_top` / `hha_core` / `THhaCfg` | **188**（94/bottom die） | die0、die7 | 校验 `haId`；L2 slice/set/way；HHA 内 DMC 通道选择 |
| L2 slice（逻辑） | `THhaCfg::getDirSet/getL2Port` | **564**（3/HHA） | 每 HHA | `globalSet % 3` 选 L2 片；片内 512 set × 10 way |
| L2Buf | `L2_Buf::TL2BufTop` / `TL2Bufless` | **188**（1/HHA） | die0、die7 | 8 bank（2 group × 4）bank 选择；bank 冲突/调度 |
| HBMC | `LpddrWrap::LPSystemTop` | **188**（1/HHA） | die0、die7 | 每 HHA 挂 2 个 DMC 通道 |
| DMC 通道 | `LpddrWrap::LPINTF` + `DRAMSim::MemorySystemTop` | **376**（188 × 2） | 每 HBMC 2 个 | 通道内二级 BA/bank/row/col 映射 |
| DMC 二级交织 | `DRAMSim::addressMapping` | 376 份执行逻辑 | 每 DMC 通道 | `ZHUQUE_BA_MODE=48`：2 bit asym BA → `%3` → 重排；48 BA 矩阵映射 |

> `top_die_cache_num=32` 只是配置值；12top_2bot 的 top die cache 实例在 `SoC.cpp` 中是注释掉的，不构成 active interleave 路径。COC 的 `p_tag_enable=false`，也不要把 COC 当 tag cache。

### 2.3 数量推导

**COC（96）**

```text
top die 数 = 12（soc_md.cfg: die_type 1 0 0 0 0 0 0 1 0 0 0 0 0 0，
             enum: 0=AI_TOP_DIE、1=AI_BOTTOM_DIE；die0/die7 为 bottom）
每 top die COC = 8（parameter_AI_top/daw.cfg:70，COALESCE_BUFFER devCnt=8）
96 = 12 × 8
```

每个 COC 配置：2 个 ring port、4 个 cache port、1 个 IO port、4 条 local pipe、**每 pipe 64 个 local set**
（共 256 set/COC）、8 way（`parameter_AI_top/coalesce_buffer.cfg:9-17,51-57`）。

**HHA（188）与每 die 94**

```text
HHA DAW 表 devCnt = 188（parameter_AI_bottom/daw.cfg:41）
memDieNum = 2
hhaAsymNum = 47（188 = 47 × 2²；代码按 domainNum=2 把其中一个 2 的因子归给 homeMemDie，
               localSymHa 实际只有 1 bit）
每 bottom die HHA = 188 / 2 = 94（hha_top.cpp:47-60，startHhaId = memDieIndex × 94）
模型对象：每 bottom die 1 个 hha_top，内含 94 个 hha_core（hha_top.cpp:52-66）
188 = 2 × 94 = 47 × 2（localSymHa） × 2（homeMemDie）
```

`haId` 全局编号：die0 为 0–93，die7 为 94–187。

**L2Buf / L2 slice / bank**

```text
L2Buf = 1/HHA = 188
模型对象：每 bottom die 1 个 TL2BufTop，内含 94 个 TL2Bufless（TL2BufTop.cpp:37-51）
L2 slice = p_l2_cnt_per_hha = 3 → 188 × 3 = 564
L2Buf bank = bank_cnt = 8 → 188 × 8 = 1504
```

依据：`parameter_AI_bottom/daw.cfg:40`（`G_L2` devCnt=188）、`hha.conf:279`、`L2Buf.csv`（`bank_cnt=8`、`bank_group_cnt=2`）。

**HBMC / DMC（188 / 376）**

```text
HBMC = 1/HHA = 188（SoC.cpp:570-581，USE_HBM_v121 分支）
模型对象：每 bottom die 94 个 LPSystemTop，每个内含 2 个 LPINTF（LPSystemTop.cpp:74-82）
DMC/HHA = mbridge_channels = 2（TopologyAndIDMap.cfg:20；hha.conf:342,467）
DMC 通道 = 188 × 2 = 376
```

**3DIO（96 条）**

```text
top 侧 = 8/top die（parameter_AI_top/daw.cfg:69，端口 0x50–0x57）× 12 = 96
bottom 侧 = 48/bottom die × 2 = 96
```

### 2.4 分布图

```text
DV200 12top_2bot（14 dies）
├─ TOP die ×12（die1–6、die8–13）
│  ├─ AIC ×10（20 个 CA port；core 只发地址，DAW 选路由 AIC 的 SMMU/CHI 适配器完成）
│  ├─ COC ×8（local 0..7；ring port 0x40–0x4f，IO port 0x50–0x57）
│  │  └─ 每个 COC：2 ring port + 4 cache port + 1 IO port + 4 pipe + 64 set/pipe
│  └─ 3DIO 链路 ×8
│
└─ BOTTOM die ×2（die0、die7）
   ├─ HHA ×94（全局 0–93 / 94–187）
   │  └─ 每 HHA：3 L2 slice、2 DMC 通道
   ├─ L2Buf ×94（1/HHA，8 bank）
   ├─ HBMC ×94（1/HHA）→ DMC 通道 ×188
   └─ 3DIO 链路 ×48
```

全局合计：COC 96、HHA 188、L2Buf 188、HBMC 188、DMC 376、3DIO 96。

### 2.5 为什么拓扑里看不到 MSD/DAW

**结论：MSD/DAW 不是 NoC 设备，没有 CHI 端口、ring CS 或 `portId`，所以不会出现在 `manyring.csv`/`TopologyAndIDMap.cfg` 的拓扑里。它们是请求路径上的地址译码逻辑 + 配置表。**

- `TDaw` 的原意是 **Dynamic Address Window**（`TDaw.h++:2-7`），`TMsdCtrlMgr` 是 **MSD address mapping window**（`TMsd.hpp:2-7`）。
- 模型里每个 die 创建 1 个 `TDaw`（`SoC_MD.cpp:324`），`TDaw` 内创建 1 个 `TMsdCtrlMgr`（`TDaw.cpp:269`）；`TSocCfg` 也创建 1 个 `TMsdCtrlMgr`（`chi_common.cpp:265-267`），HHA 从 `TSocCfg` 取用它（`hha_common.cpp:54`）。`TSocCfg` 持有 `m_pDaw` 指针（`SoC.cpp:735`、`chi_common.cpp:244-267`），本 die 的 AIC/COC/HHA 都通过 `m_socCfg.m_pDaw` 调用同一份 DAW 译码函数。
- 因此 MSD 也不是独立节点：它只是被 `TDaw`（`TDaw.cpp:794-804`）和 HHA（`hha_common.cpp:1768-1785`）复用的窗口译码逻辑。
- top die 的 `TDaw` 还额外指向代表 bottom die 的 `TDaw`（`SoC_MD.cpp:381-390`），用于读取全局 HHA port 表。这是**配置共享**，不是跨 die 的请求通路。

**核怎么和 DAW 交互：不直接交互，核的请求在 AIC 的 SMMU/CHI 适配器里顺带做 DAW 译码。**

```text
AIC core
  → TEslIntf::receiveReq（Davinci/src/TEslIntf.cpp:219-271）
  → ChiWrapper::receiveAIReq（SMMU/src/ChiWrapper.cpp:571）
  → Smmu::pushReq（SMMU/src/Smmu.cpp:126）
  → m_pDaw->getTgtPort(addr)（SMMU/src/Smmu.cpp:138）
  → req.m_tgtID
  → AA / CHIPort → ring（ring 只按 tgtPortId 路由）
```

- 地址翻译后还会在 `TChiCaTxnMgr` 里重算一次 `m_tgtID`（`TChiCaTxnMgr.cpp:3496,3606,3762`）；生成 CHI 包时由 `TPktGen.cpp:322` 写入 `flit_tgtid`。
- COC 入口的 `TCoalesceBufDecoder::preprocessReq()` 通过绑定函数调用 `getV200Cob*`（`CoalesceBuf.cpp:2613-2692`）；HHA 入口调用 `getV200HaId()`（`hha_common.cpp:2497`）。这些也都是**入口本地译码**，不是向 DAW 发事务。

**硬件位置（推断）**：按模型的调用点，DAW/MSD 译码应落在：

1. 每个 master 的 CHI/NoC 适配器（12top 模型里每个 AIC 一个 `ChiWrapper`+`Smmu`，每 top die 10 个）；
2. 每个 COC 的 ingress decoder（96 个）；
3. 每个 HHA 的 ingress decoder（188 个）。

每 die 的 DAW 是**地址窗口/端口映射的编程域**，硬件上通常是这些入口各存一份表或由配置广播，而不是一个带 CHI 端口的集中式模块。具体 RTL 划分和表项编程/广播机制不在本仓库材料内，标为**待确认**；但“DAW 是拓扑节点”这一理解可以排除。

## 3. 地址解码总流水

### 3.1 解码顺序

```text
PA
 ├─ 0) chipAddr = PA & (chip_addr_offset - 1)          # 1 TB = 0x10000000000
 ├─ 1) MSD 窗口匹配（3 选 1，按 msd.cfg 顺序）
 │     linear = PA - window.base                       # 窗口内偏移
 ├─ 2) A512 = linear >> 9                              # 512 B 交织粒度
 ├─ 3) P = IPoly(A512)                                 # 只改低 8 bit
 │     modValue = P（hha_intlv_mod_bits=0）
 ├─ 4) 拆字段：homeMemDie / localSymHa / symIdDMC / symIdBA
 │     haId、dmcChannel
 ├─ 5) top 侧：ha_port → partition → 3DIO → COC
 │     COC：local pipe / set / bank / channel / ring port
 ├─ 6) bottom 侧：HHA L2 slice/set → L2Buf bank → DMC BA/bank
 └─ 7) DMC 通道内部：二级 BA 置换 + sid/bg/ba/row/col 矩阵
```

### 3.2 MSD：3 个窗口

`parameter_base/msd.cfg`：

```text
msd_window_cnt            = 3
msd_window_enable         = 0x3fff
msd_interleave_way_cnt    = 376
base = (0x8000000000, 0xC000000000, 0x0)
size = (0x2F00000000, 0xBC0000000, 0xBC0000000)
```

`TMsdCtrlMgr::msdInfoInit()` 对每个窗口计算 `sizeMsb = 最高有效位(size-1)`：

| 窗口 | base | size | sizeMsb | sizeLsb（nWays=47） | IPoly 输入掩码位数 |
| --- | --- | --- | --- | --- | --- |
| 0 | `0x8000000000` | `0x2F00000000` | 37 | 32 | 23 |
| 1 | `0xC000000000` | `0xBC0000000` | 35 | 30 | 21 |
| 2 | `0x0` | `0xBC0000000` | 35 | 30 | 21 |

注意：

- `sizeMsb` 逐窗口计算，不是统一 34/37；
- `addrLinearize()` 返回的是 `chipAddr - base`（`TMsd.cpp:209-230`），窗口 1/2 也从各自 base 起算；
- `msd_interleave_way_cnt=376` 与 376 个 DMC 通道一一对应，是容量/带宽分布的设计口径，不直接参与 IPoly 位运算。

## 4. 第一段：DAW/IPoly 算法

### 4.1 生效模式

`parameter_AI_bottom/daw.cfg`：

```text
hha_intlv_mode       4      # 4 = ipoly_2level；不是 2，也不是 1
hha_intlv_mod_bits   0      # modValue = permuted，不做额外取模
cob_intlv_vh_seperate 1     # COC pipe 的 bit1 来自 3DIO port，而不是 BA
HApartitionNum       16
```

top die 的 `parameter_AI_top/daw.cfg:24-27` 使用同一组模式。`getV200InterleaveInfo()` 在 mode 4 下调用
`getV200InterleaveInfoIPoly_level2()`（`TDaw.cpp:280-299`）。

### 4.2 IPoly 位矩阵

IPoly 矩阵来自 `parameter_AI_bottom/daw.cfg:29-36`（top die 为 `parameter_AI_top/daw.cfg:42-49`，内容相同），共 **8 行**，行序即输出 bit 0..7；
每行的数字是参与 XOR 的输入 bit 索引：

```text
0: 0 8 12 13 14 18 21 23
1: 1 9 13 14 15 19 22
2: 2 8 10 12 13 15 16 18 20 21
3: 3 8 9 11 12 16 17 18 19 22 23
4: 4 8 9 10 14 17 19 20 21
5: 5 9 10 11 15 18 20 21 22
6: 6 10 11 12 16 19 21 22 23
7: 7 11 12 13 17 20 22 23
```

算法（`permute12BitsIPoly_level2()`，`TDaw.cpp:461-557`）：

```python
A512 = (linear >> 9)
sizeLsb = sizeMsb - ceil(log2(nWays)) + 1      # nWays = hhaAsymNum = 47
A = A512 & ((1 << (sizeLsb - 9)) - 1)          # 窗口0: 23 bit；窗口1/2: 21 bit

P = A512                                       # 注意：高位保持原值
for i, row in enumerate(ipoly_rows):           # 只重写 bit0..bit7
    v = XOR(A[b] for b in row)
    P = (P & ~(1 << i)) | (v << i)
```

要点：

- **只置换低 8 bit**；bit8 及以上原样保留。不要对整个 512 B 索引做矩阵；
- `A` 的掩码位数是 `sizeLsb - 9`，不是固定 12；
- `daw.cfg` 里的 8 行配置**覆盖**代码中的 12 行兜底矩阵；不要用注释掉的那组；
- `hha_intlv_mod_bits=0`，所以不需要 `getV200InterleaveModValue_level2()` 的 `%` 抽取，`modValue = P`。

### 4.3 拆字段与 haId/dmcChannel

12top 是 2 个 bottom die（`m_memDieNum=2`），字段从 `P` 的低位按 LSB→MSB 排列：

```text
bit0      homeMemDie      # 0 = die0，1 = die7
bit1      localSymHa      # die 内 HHA 对称位（1 bit）
bit2      symIdDMC        # HHA 内 DMC 选择（DMCBitNum = log2(376/188) = 1）
bit3..6   symIdBA         # zhuque 模式 4 bit（16 × 3）
```

```python
asym   = P % 47
home   = P[0]
lha    = P[1]
dmcSel = P[2]
baSym  = (P >> 3) & 0xF

haId       = asym * 2 + lha + 94 * home       # 0..187
dmcChannel = haId * 2 + dmcSel                # 0..375
haPipId    = dmcSel                           # HHA 内 pipe/DMC 编号
```

不要写成 `haId = P % 188`：`P % 47` 只决定 47 个非对称组，`home`/`lha` 决定组内 4 个位置，两者拼起来才是 188。

### 4.4 top 侧：partition → 3DIO → COC

top die 的 DAW 通过 `m_pRepresentBottomDieDaw` 读取 bottom 的 `m_hhaNum=188`、`m_hhaPortList[188]`，
所以 top 和 bottom 对同一个 PA 会得到同一个 `haId`（`TDaw.cpp:783-792,858-865`）。

```python
haPort = bottomDaw.m_hhaPortList[haId]

# memDieIndex 是 top die 所属 half 的编号（die1-6 为 0，die8-13 为 1）
# 跨 half：memDieIndex 与 homeMemDie 不同时，用 remote 映射
if memDieIndex != home:
    partition = portId_to_partition_map[ hha_home_remote_map_list[haPort] ]
else:
    partition = portId_to_partition_map[ haPort ]

# 12top 的 top 表每个 (partition, topDie) 只配置 1 对链路，表查询不带子索引
local3dio, ioPort = table_3dio_port_by_HApartitionId[partition][topDie]
# 代码支持每 partition 配 2 对链路；只有这种情况才用 n3DioIndexId = dmcSel & 1 选第 0/1 对

cocLocal = local3dio                          # 0..7
cocIoPort = 0x50 + local3dio
cocRingPort = 2 * local3dio + ioPort          # 0..15
cocLocalPipe = (dmcSel & 1) | (ioPort << 1)   # 0..3
cocLocalBank = (baSym >> 2) & 1
```

关键点：

- `3dio_port_by_HApartitionId` 是**表驱动**，不是算术公式；`parameter_AI_top/daw.cfg:166-182` 有 16 行 × 12 个 top die，每个 `(partition, topDie)` 只给一对 `(3DioIdx, ioPort)`；
- 代码里 `n3DioIndexId = symIdDMC & 1` 只在某 `(partition, topDie)` 配了两对链路时才用于选第 0/1 对（`TDaw.cpp:3755-3767` 的 `num3Dio==2` 分支）；12top 配置均为 1 对，故该索引不生效；
- `ha_position_aware true`（`parameter_AI_top/daw.cfg:163`）使 `TDaw::getTgtPort()` 对 COC/3DIO 目标直接用
  `getV200CobRingPortIdx()` 选 ring port（`TDaw.cpp:2916-2921`），保证“HA 位置感知”的选路；
- COC 的 `getV200CobSuperPipeId()` 返回的是**本 die 内** 0..7，不是全局 0..95；
- `ringPortCntPer3dio = 16/8 = 2`，所以 `cocRingPort = 2*local3dio + ioPort`；
- `cob_intlv_vh_seperate=1` 时 local pipe 的 bit1 来自 `ioPort`，bit0 来自 `dmcSel`，不要用 `symIdBA & 3`。

## 5. COC 内部算法（第二段，top 侧）

### 5.1 执行位置

请求到达 COC 后，`TCoalesceBufDecoder::preprocessReq()` 调用绑定到
`TCoalesceBuf` 的四个函数（`CoalesceBufDecoder.cpp:134-178`、`CoalesceBuf.cpp:2842-2845`）：

```text
m_localPipeId     = getCoalesceBufferPipeId(addr)
m_localBankId     = getCoalesceBufferBankId(addr)
m_localSetId      = getCoalesceBufferSetId(addr)
m_local3DioPortId = getCoalesceBuffer3DioPortId(addr)
m_globalSetId     = (localPipeId << localSetLogCnt) + localSetId
```

随后进入调度缓冲 → 4 条 local pipe → 锁表/合并表 → 发送请求缓冲 → ring/3DIO。

> ESL 是纯函数模型，`getV200CobSuperPipeId`、`getV200CobRingPortIdx`、`getV200CobLocalPipeId`、`getV2003dIoId`
> 各自都会重算一次完整 DAW 译码；RTL 可以在请求入口算一次并锁存这些字段。功能对齐时只要保证四个字段来自同一个 PA 即可。

### 5.2 local pipe

`p_pipe_interleave_mode=0`（`coalesce_buffer.cfg:56`）：

```python
localPipe = getV200CobLocalPipeId(addr)
          = (symIdDMC & 1) | (ioPortId << 1)      # 0..3
```

`p_pipe_interleave_mode` 还支持 1–6 的备用 XOR 公式，但 12top 只启用 0；其他模式仅作兼容。

### 5.3 local set（mode 5）

`p_set_interleave_mode=5`、`p_local_set_cnt=64`（`coalesce_buffer.cfg:52,55`）。
矩阵来自 `parameter_AI_top/daw.cfg:56-61`，**行序即输出 bit 0..5**，每行第一个数字也是输入 bit：

```text
行0: 0  8  9  10 15 18 22 23
行1: 1  8  12 13 14 18 21
行2: 2  9  13 14 15 19 22
行3: 4  9  10 12 13 17 18 19 20 23
行4: 5  9  10 11 15 18 20 21 22
行5: 6  10 11 12 16 19 21 22 23
```

```python
A = addr >> 8
localSet = 0
for i, row in enumerate(rows):          # i = 0..5
    v = XOR(A[b] for b in row)          # 行首数字 b 也参与 XOR
    localSet |= v << i
# localSet 0..63
```

常见错误：把行首数字当“输出位号”重排。正确做法是按文件顺序赋给输出 bit 0..5，行首数字仅作为输入位。

### 5.4 local bank

DAW 的交织输出：

```python
cobLocalBank = (symIdBA >> 2) & 1       # 0/1
```

但当前 `TCoalesceBuf` 把 decoder 的 `m_localBankId` 绑定到 `getCoalesceBufferBankId()`，
后者返回 `localSet & 1`（`CoalesceBuf.cpp:2680-2685,2843`），用于冲突缓冲 bank 索引。
两者不要混为一谈：

- **地址交织视图**（IntlvLog、DAW）用 `(symIdBA>>2)&1`；
- **COC 内部冲突缓冲视图**用 `localSet&1`，这是模型实现细节，不改变全局 HA/DMC 分布。

### 5.5 REQ/SNP channel

`p_top_use_snp_channel_for_req=true`、`p_channel_interleave_bit=10`、`p_xor_interleave_loop_cnt=3`
（`coalesce_buffer.cfg:7,47-48`）。`xorStride = log2(8 COC) + log2(4 pipe) = 3 + 2 = 5`：

```python
channel = ((addr >> 10) ^ (addr >> 15) ^ (addr >> 20)) & 1
# 0 = REQ, 1 = SNP
```

这个 channel 选择只影响 top ring 上用 REQ 还是 SNP 子通道，**不改变** `haId`、`dmcChannel` 或 COC 实例。

## 6. bottom 侧算法

### 6.1 HHA 归属校验

12top 的 `numa_hha_local_en=false`，`getHhaClusterId()` 返回 0；因此 `THhaCfg::getHhaId()` 等价于
188-HA 模式下的 `getHhaIdInCluster()`，后者直接调用 DAW 的 `getV200HaId()`：

```cpp
// hha_common.cpp:2494-2499
assert(m_pDaw->m_hhaIntlvHashOpt == 43);
uint32_t haId = m_pDaw->getV200HaId(addr);
tmp = haId;
```

`hha_top` 在构造时把该函数绑定回 DAW（`hha_top.cpp:107-123`），所以 top 侧选路与 bottom 侧校验使用**同一个** `haId` 公式。
HHA 收到请求后，只有 `haId == 本 hha_core 的 id` 才处理；否则说明 ring/3DIO 选路错误。

### 6.2 L2 slice / set / way

```python
pipeId    = getPipelineId(addr)        # 188-HA 模式 = getV200HaPipeId() = symIdDMC
globalSet = getDirSet(addr)            # 0..511
slice     = globalSet % 3              # p_l2_cnt_per_hha = 3
globalL2  = haId * 3 + slice           # 0..563
```

`getDirSet()` 的 normal 分支（`hha_common.cpp:4317-4354`）：

```python
p = getPipeRamAddr(addr) >> 8
s0 = p[0] ^ p[8]  ^ p[16]
s1 = p[1] ^ p[9]  ^ p[17]
s2 = p[2] ^ p[10] ^ p[18]
s3 = p[3] ^ p[11] ^ p[19]
s4 = p[4] ^ p[12]
s5 = p[5] ^ p[13]
s6 = p[6] ^ p[14]
s7 = p[7] ^ p[15]
localSet  = s0..s7
globalSet = localSet * 2 + pipeId       # m_pipeCnt = 2
```

注意：

- 上面的 8-bit XOR 是 normal 分支的**精确形式**；关键在 `getPipeRamAddr()`：mode 4 下它会先去掉 DMC/pipe 位并做 MSD 高位替换（`hha_common.cpp:4073-4118`），
  所以不要偷懒用 `(addr>>8)` 代替它；
- `globalSet` 已经包含 `pipeId`，所以 `slice = globalSet % 3` 不是简单的 `(addr>>8)%3`；
- 每个 L2 slice：512 set × 10 way × 256 B；sector 4 × 64 B。

### 6.3 L2Buf bank（bit-exact）

`TL2Bufless::peekAddrBank()`（`TL2Buf.cpp:2472-2505`），`bank_intlv_correlate_pq_en=true`、
`bank_cnt=8`、`bank_group_cnt=2`、`bank_log_size=6`：

```python
offset = addr & 0x1FF
x = ((addr >> 10) << 3) | ((addr >> 6) & 0x7)
pq = (addr >> 9) & 1
b0 = x[0]^x[2]^x[4]^x[6]^x[8]^x[10]
b1 = x[1]^x[3]^x[5]^x[7]^x[9]^x[11]
bank = pq * 4 + (b0 | (b1 << 1))        # 0..7
```

- `pq` 是 2 个 bank group 的选择位，来自 `addr[9]`；
- 每 bank 64 B，每 3 个 L2Buf 周期服务一次；8 bank 聚合约 170.7 B/cycle；
- L2Buf 不做 tag；tag 在 HHA。L2Buf 的 bank 选择与 COC 的 `localSet/localBank` 完全独立。

### 6.4 HHA 内 DMC 通道

`THhaCfg::getDmcChannel()` 在 Hi1982/1952、`pipeCnt >= dmcCntPerHha` 时（`hha_common.cpp:3753-3759`）：

```python
pipeId   = getPipelineId(addr)          # = symIdDMC，0/1
localDmc = pipeId * m_dmcCntPerPipe     # m_dmcCntPerPipe = 1
```

所以 HHA 内选 DMC0 还是 DMC1 就是 `symIdDMC`。全局 DMC 通道号：

```text
globalDmc = haId * 2 + symIdDMC          # 0..375
```

HBMC 内部再用 `ddr_id = dmc_id * num_channels + ch` 展开成全局 DMC 编号（`LPSystemTop.cpp:75-80`），
12top 每个 HBMC 的 `num_channels=2`，所以 188 × 2 = 376。不要用 HHA 内部的 `localDmc`（0/1）当全局通道号。

### 6.5 DMC 二级交织（通道内部）

每个 DMC 通道收到的是已经“按 HHA/DMC 分好”的地址；通道内部还要做一次 BA/bank 打散。
`parameter_base/public.ini`：

```text
ZHUQUE_ENABLE      = true
ZHUQUE_BA_MODE     = 48
IPOLY_INTLV_MODE   = 1
INTLV_LOG_SIZE     = 9
```

`DRAMSim::addressMapping()`（`AddressMapping.cpp:92-180`）在 `ZHUQUE_BA_MODE=48` 下：

```python
sizeMsb_2nd = 29
sizeLsb_2nd = 28
pipeAddr = addr & ((1 << 28) - 1)
asymIdBA = (addr >> 28) & 0x3                # bit28..29
permuted = pipeAddr >> 9                     # IPOLY_INTLV_MODE=1：不做二级 XOR
asymIdBA_2nd = (permuted | (asymIdBA << 19)) % 3
offset = addr & 0x1FF
modAddr = ((permuted << 9) + offset) | (asymIdBA_2nd << 28)
modAddr[8] ^= modAddr[12]                    # bit8 = bit8 ^ bit12
```

之后用 `MATRIX_SID/BG/BA/ROW/COL` 做矩阵 XOR，得到 `sid/group/bank/row/col`。
`ZHUQUE_BA_MODE=48` 时 `NUM_GROUPS` 从 16 调整为 12（`AddressMapping.cpp:434-437`），这是 48 BA 模式的一部分。

要点：

- 二级交织是**每个 DMC 通道内部**的 3-way BA 打散，不改变 `haId`/`dmcChannel`；
- `IPOLY_INTLV_MODE=1` 时 `xor_map_2nd()` 不参与；不要误开 mode 2；
- 不要和第一段 DAW 的 IPoly 混淆：第一段在 512 B 粒度上选 HHA/DMC，第二段在 DMC 内选 BA/bank。

## 7. 硬件执行流程（请求路径）

### 7.1 总时序

```text
AIC（top, 1.5 GHz）
  │ PA + AXI/CHI 请求
  ▼
AIC 的 SMMU/CHI 适配器（DAW `getTgtPort` → tgtid/COC ring port）
  ▼
top ring（2.5 GHz）
  │  按 tgtid 路由到对应 COC ring port
  ▼
COC（2.5 GHz，96 选 1）
  │  decoder：local pipe / set / bank / channel / 3DIO port
  │  coalesce / lock table / 4 条 local pipe
  ▼
3DIO（2.5 GHz，按 partition/topDie/ioPort 选链路）
  ▼
bottom ring（1.8 GHz）
  │  按 haId 对应的 HHA port 路由
  ▼
HHA（1.8 GHz，188 选 1）
  │  getV200HaId 校验；L2 slice/set/way；DMC local channel
  ▼
L2Buf（1.8 GHz，1/HHA）
  │  peekAddrBank → 8 bank 选择
  ▼
DMC（1.6 GHz，2/HHA）
     addressMapping：二级 BA/bank/row/col
```

### 7.2 各阶段“谁算、算什么”

| 阶段 | 执行模块 | 计算内容 | 是否重算 `haId` |
| --- | --- | --- | --- |
| AIC SMMU/CHI 注入 | `Smmu::pushReq` → `TDaw::getTgtPort`/`getV200CobRingPortIdx` | COC ring port（0..15） | 是（完整 DAW 一次） |
| COC 入口 | `TCoalesceBufDecoder::preprocessReq` | pipe/set/bank/channel/3DIO port | 是（按字段重复调用） |
| COC 流水 | 合并/锁表/冲突/旁路 | 不改变地址映射 | 否 |
| 3DIO | `T3Dio` | 只按 `(local3dio, ioPort)` 选物理链路 | 否 |
| bottom ring | ring 路由 | 按 HHA port 选 CS/方向 | 否 |
| HHA | `THhaCfg::getHhaId/getDirSet/getL2Port/getDmcChannel` | HA 校验、L2 slice/set、DMC 通道 | 是（`getV200HaId`） |
| L2Buf | `TL2Bufless::peekAddrBank` | bank 0..7 | 否 |
| DMC | `DRAMSim::addressMapping` | BA/bank/row/col | 否 |

### 7.3 响应路径

读数据/写响应的返回路径使用与请求相同的 `haId → HHA port → 3DIO → COC ring port → AIC` 选路结果，
但**不重新做交织**；DMC/L2Buf 只按已计算的 bank/set 取数。实现时可以把请求阶段的结果锁存在事务上下文
（`haId`、`dmcChannel`、`cocId`、`cocRingPort`、`localPipe`、`localSet`、`channel`）中，响应阶段直接复用，
避免同一 PA 在不同阶段算出不同结果。

## 8. 配置值速查（12top_2bot）

| 参数 | 值 | 位置 |
| --- | --- | --- |
| 交织粒度 | 512 B（`interleave_log_size=9`） | `TopologyAndIDMap.cfg:176`（top/bottom） |
| chip 地址窗口 | 1 TB（`chip_addr_offset=0x10000000000`） | `parameter_AI_bottom/daw.cfg:63` |
| MSD 窗口 | 3 个，way=376 | `parameter_base/msd.cfg` |
| IPoly 模式 | `hha_intlv_mode=4`（level2），`mod_bits=0` | `parameter_AI_bottom/daw.cfg:11-12` |
| IPoly 行数 | 8 行（bit0..7） | `parameter_AI_bottom/daw.cfg:29-36` |
| HA 非对称组 | `hhaAsymNum=47` | 由 188 和 `domainNum=2` 推出（`TDaw.cpp:1762-1776`） |
| BA 对称位 | 4 bit（zhuque） | `TDaw.cpp:801` |
| COC 数/top die | 8 | `parameter_AI_top/daw.cfg:70` |
| COC ring port | 2/COC，16/die | `coalesce_buffer.cfg:9-13` |
| COC IO port | 1/COC，8/die（0x50–0x57） | `coalesce_buffer.cfg:15`、`parameter_AI_top/daw.cfg:69` |
| COC pipe | 4/COC | `coalesce_buffer.cfg:51` |
| COC local set | 64/pipe | `coalesce_buffer.cfg:52` |
| COC way | 8/pipe | `coalesce_buffer.cfg:53` |
| COC set 模式 | 5 | `coalesce_buffer.cfg:55` |
| COC pipe 模式 | 0 | `coalesce_buffer.cfg:56` |
| COC channel | bit10 ^ bit15 ^ bit20 | `coalesce_buffer.cfg:47-48` |
| HHA/top die | 0（top 无 HHA） | 拓扑 |
| HHA/bottom die | 94 | `parameter_AI_bottom/daw.cfg:41`、`hha_top.cpp:47-60` |
| L2 slice/HHA | 3 | `hha.conf:279` |
| L2 set/slice | 512 | `hha.conf:367-369` |
| L2Buf/HHA | 1 | `parameter_AI_bottom/daw.cfg:40`、`SoC.cpp:593-596` |
| L2Buf bank | 8（2 group × 4） | `L2Buf.csv` |
| DMC/HHA | 2 | `parameter_AI_bottom/TopologyAndIDMap.cfg:20`、`hha.conf:467` |
| DMC 二级模式 | `ZHUQUE_BA_MODE=48`、`IPOLY_INTLV_MODE=1` | `parameter_base/public.ini:42-45` |

## 9. 自检与锚点

### 9.1 范围检查

| 字段 | 合法范围 |
| --- | --- |
| `haId` | 0..187 |
| `dmcChannel` | 0..375 |
| `homeMemDie` | 0/1 |
| `symIdDMC` | 0/1 |
| `symIdBA` | 0..15 |
| `cocLocal` | 0..7 |
| `cocRingPort` | 0..15 |
| `cocLocalPipe` | 0..3 |
| `localSet` | 0..63 |
| `L2 slice` | 0..2 |
| `globalSet` | 0..511 |
| `L2Buf bank` | 0..7 |
| `channel` | 0/1 |

### 9.2 单地址锚点

`pa = 0x90c0000000`（窗口 0）：

```text
linear      = 0x10c0000000
A512        = 0x8600000
A(masked)   = 0x600000
P           = 0x860009f
asym        = 23
homeMemDie  = 1
localSymHa  = 1
symIdDMC    = 1
symIdBA     = 3
haId        = 141
dmcChannel  = 283
COC set     = 28
channel     = 0（REQ）
```

该锚点用于公式自洽性；若与 ESL `IntlvLog` 不同，以 ESL 为准，并同步更新 `09` 的锚点与待确认项（O7）。

### 9.3 分布检查（af01）

对 423,360 个读地址（120 block × 3528，步长 512 B）：

- 每个 HHA 命中 2251–2252 次；
- 每个 DMC 通道 1125–1126 次；
- 若分布明显偏斜，优先检查：IPoly 是否误用 12 行兜底、`sizeLsb` 是否取错、`hhaAsymNum` 是否被当成 188。

### 9.4 守恒检查

同一个 PA 在 AIC、COC、3DIO、HHA、L2Buf、DMC 各层解码出的 `haId`/`dmcChannel` 必须一致。
建议在 trace 中随机抽 1000 条，逐条比对；任何一层不一致都说明该层用了不同的 MSD 窗口或不同的 `sizeLsb`。

## 10. 常见误区

1. **把 `hha_intlv_mode` 当成 2**：12top 是 4（IPoly level2），代码里 12 行矩阵只是兜底，配置的 8 行才生效。
2. **对整个地址做 IPoly**：只对 `A512` 的低 8 bit 做，bit8 以上保留。
3. **`haId = P % 188`**：正确是 `P % 47` 再拼 `homeMemDie`/`localSymHa`。
4. **把 top 的 `cocLocal` 当全局 COC 编号**：`getV200CobSuperPipeId` 返回 0..7；全局 = `8*(topDiePos-1) + cocLocal`。
5. **把 COC ring port 算成 `cocLocal`**：应乘 2 再加 `ioPort`（每 COC 2 个 ring port）。
6. **把 HHA 内部 DMC 0/1 当全局通道号**：全局 = `haId*2 + symIdDMC`。
7. **把 L2Buf bank 当成 L2 slice**：L2 slice 是 HHA 内的 3 个逻辑片，L2Buf 是 HHA 的 8-bank 数据缓冲。
8. **把 COC set 矩阵的行首数字当输出位**：行序才是输出 bit，行首数字是输入 bit。
9. **把 DMC 二级 BA 置换当成第一段交织**：它只在 DMC 通道内部生效，不改变 `haId`/`dmcChannel`。
10. **在响应路径重新算地址**：应复用请求阶段锁存的选路结果，避免同一 PA 在不同阶段使用不同窗口。

## 11. 源码索引

| 功能 | 文件:行 |
| --- | --- |
| MSD 窗口初始化/线性化 | `esl/MODEL/Utility/TMsd.cpp:114-230` |
| AIC 请求入口 DAW 选路 | `esl/MODEL/Davinci/src/TEslIntf.cpp:219-271`；`esl/MODEL/SMMU/src/ChiWrapper.cpp:571-580`；`esl/MODEL/SMMU/src/Smmu.cpp:126-138`；`esl/MODEL/SMMU/src/TPktGen.cpp:322` |
| DAW 模式分派 | `esl/MODEL/Utility/TDaw.cpp:280-299` |
| IPoly level2 置换 | `esl/MODEL/Utility/TDaw.cpp:461-557` |
| 一级字段拆分/haId/DMC | `esl/MODEL/Utility/TDaw.cpp:779-934` |
| COC local set | `esl/MODEL/Utility/TDaw.cpp:1070-1154` |
| COC ring port/pipe/bank | `esl/MODEL/Utility/TDaw.cpp:885-911` |
| COC decoder 调用顺序 | `esl/MODEL/TOP_DIE/COALESCE_BUFFER/src/CoalesceBufDecoder.cpp:134-178` |
| COC pipe/set/bank/channel | `esl/MODEL/TOP_DIE/COALESCE_BUFFER/src/CoalesceBuf.cpp:2611-2787` |
| HHA HA 归属 | `esl/MODEL/MATA/hha_common.cpp:2494-2499,3217-3223` |
| HHA L2 set/slice | `esl/MODEL/MATA/hha_common.cpp:4171-4354,4497-4584` |
| HHA DMC 通道 | `esl/MODEL/MATA/hha_common.cpp:3674-3786` |
| L2Buf bank | `esl/MODEL/L2Buffer/src/TL2Buf.cpp:2472-2505` |
| DMC 二级交织 | `esl/MODEL/HBM_121/DDR_MST/AddressMapping.cpp:92-180,420-449` |
| 每 die TDaw 创建 | `esl/MODEL/SoC_MP_1982/src/SoC_MD.cpp:324`（active 路径） |
| COC 创建（8/top die） | `esl/MODEL/SoC_MP_1982/src/SoC.cpp:170-176` |
| HHA 创建（94/bottom die） | `esl/MODEL/MATA/hha_top.cpp:47-66` |
| L2Buf 创建 | `esl/MODEL/SoC_MP_1982/src/SoC.cpp:591-596`；`esl/MODEL/L2Buffer/src/TL2BufTop.cpp:37-51` |
| HBMC/DMC 创建 | `esl/MODEL/SoC_MP_1982/src/SoC.cpp:570-581`、`esl/MODEL/HBM_121/src/LPSystemTop.cpp:27-83` |
| 3DIO 创建/连接 | `esl/MODEL/SoC_MP_1982/src/SoC_MD.cpp:941-998` |
| 配置：MSD | `parameter_base/msd.cfg` |
| 配置：bottom DAW | `parameter_AI_bottom/daw.cfg:9-42,63` |
| 配置：top DAW | `parameter_AI_top/daw.cfg:23-70,163-182` |
| 配置：COC | `parameter_AI_top/coalesce_buffer.cfg:7-17,47-57` |
| 配置：HHA/L2Buf | `parameter_AI_bottom/hha.conf:279,342,467`、`L2Buf.csv` |
| 配置：DMC | `parameter_base/public.ini:41-45` |

## 12. 与 `09_interleaving.md` 的分工

- `09` 是**地址公式规范**：给出可直接实现为纯函数的位运算、MSD 窗口、IPoly 矩阵、锚点和自检；
- 本文是**硬件执行规范**：给出模块划分、实例数量、分布、每级由谁执行、请求/响应路径上的计算顺序；
- 实现新模型时，先用 `09` 的公式做单元测试，再用本文的模块计数和分布做系统级自检（各层守恒、af01 分布）。
