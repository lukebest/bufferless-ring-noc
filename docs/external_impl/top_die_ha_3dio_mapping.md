# Top Die 请求的 HA → 3DIO 映射规则

> 适用配置：`export_dv200_12top_2bot`（12 top die + 2 bottom die；die0/7 为 bottom，
> die1-6/8-13 为 top）。
> 结论基于 `parameter_AI_top/daw.cfg`、`parameter_AI_bottom/daw.cfg`、
> `esl/MODEL/Utility/TDaw.cpp` 与 `esl/MODEL/SoC_MP_1982/src/SoC_MD.cpp`。
> 关键运行时开关：`hha_intlv_mode 4`（IPoly level2）、`ha_position_aware true`、
> `HApartitionNum 16`。

---

## 0. 一句话总结

当前 partition 表是**两级映射**：

```
HA port  --(portId_to_partition_map，每 6 个连续 port 一组)-->  partition p (0~15)
partition p --(3dio_port_by_HApartitionId，butterfly)-->  (3DIO idx, port)
```

- **HA → partition**：同 domain 查表等价于 `p = ((ha_port & 0xffff) - 0x200) / 6`；
  跨 domain 时 top die 会先用 `hha_home_remote_map_list` 把远端 HA 映射到本地配对 HA，
  再查表（见 §2.4）。
- **partition → 3DIO idx**：不是连续映射，而是一个 **butterfly 排列**；`p` 与 `p+8`
  复用同一个 3DIO index/实例，用 port bit 区分。
- **top die 用局部 3DIO idx 0~7**，**bottom die 用全局 3DIO idx 0~47**（每颗 bottom
  die 各自从 0 编号），二者差一个 `base(topDie)`。
- **源 AI core 不影响 3DIO 选择**：同一 top die 上不同 AIC 访问同一地址，走同一条 3DIO；
  影响选择的是地址命中的 HA/partition（跨 domain 时先映射到本地配对 HA）、top die
  所属 group 和 domain。

---

## 1. 数据来源

映射表真正生效的是这两个文件（`coalesce_buffer.cfg` 等端口参数见 §4.1 与 §7）：

| 文件 | 关键表 |
|---|---|
| `parameter_AI_top/daw.cfg` | `portId_to_partition_map`（HA 段）、`3dio_port_by_HApartitionId`（局部 idx 0~7） |
| `parameter_AI_bottom/daw.cfg` | `portId_to_partition_map`（HA 段）、`3dio_port_by_HApartitionId`（全局 idx 0~47）、`hha_home_remote_map_list`、`3Dio_link_connect`、`3dio_port_by_sllcId`（bottom SLLC→top 对照） |

> 注意：12top_2bot 的 `daw.cfg` 中没有 `3Dio_to_HA_mapping` 表；代码仍保留旧格式解析
> （`TDaw.cpp:2491`），但当前配置不走它。当前运行时用的是
> `portId_to_partition_map` + `3dio_port_by_HApartitionId`。
> 旧版文档提到的 `d2dsllc_port_by_partitionId` 在 12top_2bot 中也不存在，不要按那个表名找。

代码解析位置：

| 表 / 配置 | 解析代码 |
|---|---|
| `portId_to_partition_map` | `TDaw.cpp:2312` → `m_portIdToPartitionMap` |
| `3dio_port_by_HApartitionId` | `TDaw.cpp:2240` → `m_3DioPortSelectByPartitionIdList` |
| `3dio_port_by_sllcId` | `TDaw.cpp:2268` → `m_3DioPortSlectBySllcIdList` |
| `hha_home_remote_map_list` | `TDaw.cpp:1927` → `m_hhaHomeRemoteMap` |
| `3Dio_link_connect` | `TDaw.cpp:2088` → `m_3DioConnectInfoList` |
| `HApartitionNum` | `TDaw.cpp:2229` → `m_partitionNum` |

消费路径：

| 函数 | 作用 |
|---|---|
| `getPartitionIdFromHaPortId()` `TDaw.cpp:1232` | HA port → partition；跨 domain 时重映射 |
| `getPartitionIdFromPortId()` `TDaw.cpp:1250` | 按 `portId_to_partition_map` 查表，`cvtDiePortId()` 去 chip 位 |
| `get3DioPortIdxByPartionId()` `TDaw.cpp:3755` | partition + die → (3DIO idx, port) |
| `getV200InterleaveInfo()` `TDaw.cpp:280` | 地址 → HA / partition / 3DIO / COB；按 `hha_intlv_mode` 分派 |
| `getV200InterleaveInfoIPoly_level2()` `TDaw.cpp:779` | 12top `hha_intlv_mode=4` 的实际实现 |
| `getV200CobRingPortIdx()` `TDaw.cpp:1043` | 地址 → COB ring port |
| `getTgtPort()` `TDaw.cpp:2902` | AIC 请求的 `flit_tgtid` |
| `get3DioPortIdx()` `TDaw.cpp:3666` | ring bridge 的 3DIO 选择 |
| `getPaPort()` `TDaw.cpp:3920` | top→bottom / bottom→top 的端口选择 |
| `getV2003dIoId()` `TDaw.cpp:1156/1163` | 取 0/1 port bit / 按 partition+die+io 反查 |

---

## 2. 第一层：HA port → partition

### 2.1 规则

```
partition = ((ha_port & 0xffff) - 0x200) / 6    // port_id_bits = 16
```

> 这是**同 domain 查表结果的等价公式**，不是代码里的算术。
> `getPartitionIdFromPortId()` 实际遍历 `m_portIdToPartitionMap`；
> `getPartitionIdFromHaPortId(portId, false)` 还会先做跨 domain 重映射（见 §2.4）。

即 **每 6 个连续 HA port 属于同一个 partition**：

| partition | HA port（bottom die 0） | HA port（bottom die 7，0x7 前缀） |
|---|---|---|
| 0 | 0x200 ~ 0x205 | 0x70200 ~ 0x70205 |
| 1 | 0x206 ~ 0x20b | 0x70206 ~ 0x7020b |
| 2 | 0x20c ~ 0x211 | 0x7020c ~ 0x70211 |
| 3 | 0x212 ~ 0x217 | 0x70212 ~ 0x70217 |
| 4 | 0x218 ~ 0x21d | 0x70218 ~ 0x7021d |
| 5 | 0x21e ~ 0x223 | 0x7021e ~ 0x70223 |
| 6 | 0x224 ~ 0x229 | 0x70224 ~ 0x70229 |
| 7 | 0x22a ~ 0x22f | 0x7022a ~ 0x7022f |
| 8 | 0x230 ~ 0x235 | 0x70230 ~ 0x70235 |
| 9 | 0x236 ~ 0x23b | 0x70236 ~ 0x7023b |
| 10 | 0x23c ~ 0x241 | 0x7023c ~ 0x70241 |
| 11 | 0x242 ~ 0x247 | 0x70242 ~ 0x70247 |
| 12 | 0x248 ~ 0x24d | 0x70248 ~ 0x7024d |
| 13 | 0x24e ~ 0x253 | 0x7024e ~ 0x70253 |
| 14 | 0x254 ~ 0x259 | 0x70254 ~ 0x70259 |
| 15 | 0x25a ~ 0x25f | 0x7025a ~ 0x7025f |

验证：top/bottom 两份 `portId_to_partition_map` 的 HA 段各 192 条（16×12，含两颗 die
和缺口 port），全部满足上式，0 个例外；其中实际存在的 HHA 是 188 个（见 §2.2/§2.3）。

### 2.2 两个细节

1. **0x70000 是 die7 的 die-id 位**（`soc_md.cfg:19` 的 `port_id_bits 16`），
   不是 HA 编号的一部分。
   `getPartitionIdFromPortId()` 先 `cvtDiePortId()` 去掉 chip 位（`TDaw.cpp:3519`），
   die 位保留；`portId_to_partition_map` 同时列出了 `0x200` 与 `0x70200` 两种写法，
   所以它们都能查到同一个 partition。不要理解成“代码把 0x70000 减掉了”。

2. **当前是 94-HA/bottom die（188 total）配置**：HHA DAW port list 里少了 `0x254`、`0x255`
   （对应 `0x70254`、`0x70255`），所以：
   - partition 14 在**每颗** bottom die 上只有 4 个 HA（0x256 ~ 0x259）；两颗 bottom die 共 8 个；
   - partition 15 在每颗 bottom die 上有 6 个 HA（0x25a ~ 0x25f）；两颗共 12 个；
   - 但 `portId_to_partition_map` 里仍然列出了 0x254/0x255 和 0x70254/0x70255，查表不会 miss。

### 2.3 HHA DAW port list

`parameter_AI_bottom/daw.cfg:41` 的 `Cube_DAW_entry (HHA, ...)` 定义了 188 个 HA port：

- bottom die 0：`0x200 ~ 0x25f`（去掉 0x254/0x255，共 94 个）
- bottom die 7：`0x70200 ~ 0x7025f`（去掉 0x70254/0x70255，共 94 个）

列表顺序不是全局升序：先列 die0 的 94 个（0x200~0x253、0x256~0x25f），
再列 die7 的 94 个。`m_hhaNum = m_devCnt = 188`，`m_portCntPerDev = 1`，所以
**HA id i → `m_hhaPortList[i]`**，即 port list 顺序就是 HA id 顺序；top die 通过
`m_pRepresentBottomDieDaw->m_hhaPortList` 使用同一张表。

### 2.4 跨 domain 的 partition 重映射（top die 必看）

在实例化的 die 中，12top_2bot 有 2 个 domain：die0 + top1-6 为 domain0，
die7 + top8-13 为 domain1。对应关系是 **top1-6 ↔ bottom0，top8-13 ↔ bottom7**。
top die 的地址可能命中另一颗 bottom die 上的 HA。此时
`getV200InterleaveInfoIPoly_level2()` / `getV200InterleaveInfoRand()` 都走同一段判断：

```cpp
if (m_memDieIndex != homeMemDieId && m_memDieNum > 1)
    partitionId = getPartitionIdFromHaPortId(ha_port_id, false);
else
    partitionId = getPartitionIdFromHaPortId(ha_port_id, true);
```

`sameDomain=false` 时，`getPartitionIdFromHaPortId()` 先用 `m_hhaHomeRemoteMap`
（配置表 `hha_home_remote_map_list`，只写在 bottom `daw.cfg`；top 通过
`m_pRepresentBottomDieDaw->m_hhaHomeRemoteMap` 使用）把远端 HA port 映射到本地
bottom die 上的配对 HA，再用配对 HA 查 partition。因此：

- **不能**直接拿远端 HA port 的 `(port-0x200)/6` 当 partition；
- 3DIO 仍然选本地 bottom die 到本 top die 的 8 条 link；
- 进入本地 bottom die 后，再由 D2D SLLC 转到远端 bottom die。

例：`hha_home_remote_map_list` 中 `0x200 ↔ 0x7025d`。top die1（domain0）访问 home HA
为 `0x7025d` 的地址时，partition 按本地配对 HA `0x200` 算为 p0，走 local 3DIO 0 /
COB ring port `0x40 + 0*2 + 1 = 0x41`；若误按 `0x7025d` 自己的 p15 算，会得到
local 3DIO 4 / `0x48`，方向就错了。

---

## 3. 第二层：partition → (3DIO idx, port)

### 3.1 紧凑公式

对 partition `p`（0~15）：

```c
g    = p / 2;          // 0~7
pair = g & 3;          // 0~3
half = g >> 2;         // 0: p<8, 1: p>=8

// 基础 butterfly 排列
A_idx = (p % 2 == 0) ? pair : 7 - pair;

// 按 top die 所在半区选择
if (group A) {          // top die 1,2,3,8,9,10
    local_3dio = A_idx;
    port       = 1 - half;
} else {                // group B: top die 4,5,6,11,12,13
    local_3dio = A_idx ^ 3;
    port       = half;
}

global_3dio = base(topDie) + local_3dio;
```

其中：

```c
base(topDie) = (topDie - 1) * 8;   // top die 1~6，挂在 bottom die 0
base(topDie) = (topDie - 8) * 8;   // top die 8~13，挂在 bottom die 7
```

### 3.2 速查表

| p | g | pair | half | group A: idx / port | group B: idx / port | HA 范围 |
|---|---|---|---|---|---|---|
| 0 | 0 | 0 | 0 | **0 / 1** | **3 / 0** | 0x200-0x205 |
| 1 | 0 | 0 | 0 | **7 / 1** | **4 / 0** | 0x206-0x20b |
| 2 | 1 | 1 | 0 | **1 / 1** | **2 / 0** | 0x20c-0x211 |
| 3 | 1 | 1 | 0 | **6 / 1** | **5 / 0** | 0x212-0x217 |
| 4 | 2 | 2 | 0 | **2 / 1** | **1 / 0** | 0x218-0x21d |
| 5 | 2 | 2 | 0 | **5 / 1** | **6 / 0** | 0x21e-0x223 |
| 6 | 3 | 3 | 0 | **3 / 1** | **0 / 0** | 0x224-0x229 |
| 7 | 3 | 3 | 0 | **4 / 1** | **7 / 0** | 0x22a-0x22f |
| 8 | 4 | 0 | 1 | **0 / 0** | **3 / 1** | 0x230-0x235 |
| 9 | 4 | 0 | 1 | **7 / 0** | **4 / 1** | 0x236-0x23b |
| 10 | 5 | 1 | 1 | **1 / 0** | **2 / 1** | 0x23c-0x241 |
| 11 | 5 | 1 | 1 | **6 / 0** | **5 / 1** | 0x242-0x247 |
| 12 | 6 | 2 | 1 | **2 / 0** | **1 / 1** | 0x248-0x24d |
| 13 | 6 | 2 | 1 | **5 / 0** | **6 / 1** | 0x24e-0x253 |
| 14 | 7 | 3 | 1 | **3 / 0** | **0 / 1** | 0x254-0x259 |
| 15 | 7 | 3 | 1 | **4 / 0** | **7 / 1** | 0x25a-0x25f |

### 3.3 排列的由来

12top_2bot 的 `parameter_AI_bottom/daw.cfg` **没有** `d2dsllc_port_by_partitionId` 这张表；
HA partition→3DIO 的唯一来源就是上面的 `3dio_port_by_HApartitionId`。把 p0、p2、p8 三行摊开
（bottom `daw.cfg:244-259`，top 对应 `:166-182`；只列 domain0 的 top1-6，
domain1 的 top8-13 数值相同）：

```
p0: (1, 0,1) (2, 8,1) (3,16,1) (4,27,0) (5,35,0) (6,43,0)
p2: (1, 1,1) (2, 9,1) (3,17,1) (4,26,0) (5,34,0) (6,42,0)
p8: (1, 0,0) (2, 8,0) (3,16,0) (4,27,1) (5,35,1) (6,43,1)
```

规律：

- 基础排列 `A_idx` 把每颗 top die 的 8 个局部 3DIO 按 `0/7、1/6、2/5、3/4` 成对；
- `p0/p1` 的 `A_idx` 用 pair0，`p2/p3` 用 pair1，`p4/p5` 用 pair2，`p6/p7` 用 pair3；
  偶数 partition 取低 link，奇数 partition 取高 link；
- `p` 与 `p+8` 用同一个 `A_idx`，port bit 相反（group A：1→0；group B：0→1）；
- group A 直接使用 `A_idx`；group B 对 `A_idx` 做 `^3` 镜像（`0↔3、1↔2、4↔7、5↔6`）。
  这是配置表的实际取值，配置/代码里没有注释具体物理原因。

同样的 butterfly 也出现在 bottom 的 `3dio_port_by_sllcId`（`TDaw.cpp:2268` 解析）里：
group A（top1-3/8-10）的局部 pair 是 `0x00~0x03 → (0,7)`、`0x04~0x07 → (1,6)`、
`0x08~0x0b → (2,5)`、`0x0c~0x0f → (3,4)`；group B（top4-6/11-13）同样做 `^3`
镜像（例如 0x00 行 top4 的全局 pair 是 `(27,28)`，即局部 `(3,4)`），port bit
也保持 group A=1 / group B=0。
但那张表是 **SLLC port → 3DIO** 的路径（bottom→top），不是 partition 表，不要混用。

---

## 4. 第三层：top 局部 idx vs bottom 全局 idx

### 4.1 编号空间

| 侧 | 3DIO 数量 | port 数 | 表里的 idx | port 字段含义 |
|---|---|---|---|---|
| top die | 8 | 16 个 COB ring port（2/3DIO）；表项 port 为 0/1 | **局部 0~7** | 选该 3DIO 对应的 COB ring port（同时作为 pipe 选择 bit） |
| bottom die | 48 | 96 个物理 port（2/3DIO） | **每颗 bottom die 内全局 0~47** | 物理 3DIO port（0/1） |

> 注意 top 侧：每个 3DIO 本身只有 **1** 个物理 CHI port
> （`esl/MODEL/3DIO/src/3Dio.cpp:235-241`，
> `m_3DioPortNumPerBottomDie / m_3DioNum = 8 / 8 = 1`；top 的 `3Dio_daw_entry`
> 只列 8 个 port），它连到所属 COB 的 IO port。表里的 0/1 不是“3DIO 的 2 个 top port”，
> 而是该 3DIO 所属 COB 的 2 个 ring port（0x40+2*i、0x40+2*i+1）。

### 4.2 base 对照

| top die | bottom die | base |
|---|---|---|
| 1 | 0 | 0 |
| 2 | 0 | 8 |
| 3 | 0 | 16 |
| 4 | 0 | 24 |
| 5 | 0 | 32 |
| 6 | 0 | 40 |
| 8 | 7 | 0 |
| 9 | 7 | 8 |
| 10 | 7 | 16 |
| 11 | 7 | 24 |
| 12 | 7 | 32 |
| 13 | 7 | 40 |

即：

```
global = base(topDie) + local
```

### 4.3 物理连线（3Dio_link_connect）

`parameter_AI_bottom/daw.cfg:133` 起（字段注释在 `:131`）：

```
3Dio_link_connect 0 0  1 0 0 0   // bottom 0  global 0  -> top 1 local 0, COB 0
3Dio_link_connect 0 1  1 1 1 0   // bottom 0  global 1  -> top 1 local 1, COB 1
...
3Dio_link_connect 0 47 6 7 7 0   // bottom 0  global 47 -> top 6 local 7, COB 7
3Dio_link_connect 7 0  8 0 0 0   // bottom 7  global 0  -> top 8 local 0, COB 0
...
```

字段（配置注释）：`srcDieId srcIoId tgtDieId tgtIoId coalesceBufId coalesceBufIoPortId`；
代码 `IoConnectInfo`（`TDaw.h++:84-92`）里对应 `bufId` / `bufIoPortId`。

规律：

- `srcIo = 该 bottom die 内的 global 3DIO idx`
- `tgtIo = local 3DIO idx`
- `bufId = local 3DIO idx`
- `bufIoPortId`（配置里的 `coalesceBufIoPortId`）在本配置全为 0
- 所以 **COB i（IO port） ↔ 3DIO i ↔ top 局部 3DIO i**，1:1 固定连线；
  COB i 的 ring port 是 `0x40 + 2*i`、`0x40 + 2*i + 1`，不要把它和 `bufId=i`
  混为一谈。

### 4.4 COB 与 3DIO 的物理连接

`SoC_MD::initial3Dio()`（`esl/MODEL/SoC_MP_1982/src/SoC_MD.cpp:929`）：

- 每条 `3Dio_link_connect` 建立一个 T3Dio；
- top 侧 port 通过 `setOppositePort()` 接到 `m_coalesceBufList[bufId]` 的 IO port
  （top 的 `p_io_port_cnt=1`，见 `parameter_AI_top/coalesce_buffer.cfg:15`）；
- bottom 侧 port 接到 bottom die 的 ring scheduler bridge（`connectSchedulerBridge`）。

本模型没有实例化 `MUX_3DIO`；`SoC_MD.cpp:938` 只剩被注释掉的
`CHI_MUX3DIO::TMux3dio*` 指针，COB 的 IO port 直接连到 3DIO 的 top 侧 port。

---

## 5. 请求路径与代码落点

### 5.1 AIC 请求（top → bottom）

```
AIC core
  └─ ChiWrapper 调 DAW getTgtPort(addr, ..., dawBypassType)
       └─ getTgtPort()  TDaw.cpp:2902
            ├─ getTgtEntry(): DAW_NO_BYPASS 时跳过 3DIO，选 COALESCE_BUFFER
            └─ m_haPosAware（TDaw.cpp:2917）:
                 coaRingPortIdx = getV200CobRingPortIdx(addr)   TDaw.cpp:1043
                 tgtid = catChipDiePortId(m_coalesceBufPortList[coaRingPortIdx])
                         // port 段 0x40 ~ 0x4f，再带上本 top die 的 die-id 位
  └─ top ring 按 tgtid 路由到对应 COB ring port
       └─ COB decoder:
            m_local3DioPortId = getV2003dIoId(addr)             CoalesceBufDecoder.cpp:148
       └─ ioPortReqSchd() 将 m_local3DioPortId 作为 dst3dioChnlId，选择 COB IO 侧内部通道
            └─ COB IO port 固定连到 3DIO（COB i ↔ 3DIO i）
```

关键点：

- `getTgtPort()` 的 `m_haPosAware` 分支（`TDaw.cpp:2917`）只按地址算，**完全不看 `srcId`**；
  所以同 top die 上不同 AIC 访问同一地址，3DIO 选择相同。源 top die 的 group/domain 仍会影响结果。
- `getV200CobRingPortIdx()` 走 `getV200InterleaveInfo()`（`TDaw.cpp:280`）。12top 的
  `hha_intlv_mode=4`，实际分派到 `getV200InterleaveInfoIPoly_level2()`（`TDaw.cpp:779`），
  **不是** `getV200InterleaveInfoRand()`（那是 mode 3，`TDaw.cpp:936`）。
- 地址 → HA → partition → `get3DioPortIdxByPartionId()`（`TDaw.cpp:3755`）→
  `cobRingPortIdx = local_3dio * ringPortCntPer3dio + port`。
- 本用例 `m_coalesceBufPortList.size() = 16`、`m_3DioPortNum = 8`
  （top `Cube_DAW_entry (3DIO, ..., 8, 0x50..0x57)`），所以
  `ringPortCntPer3dio = 2`，`cobRingPortIdx = local_3dio * 2 + port`。
- 这个“port 直接成为 ring port”还依赖 `cob_intlv_vh_seperate 1`
  （`parameter_AI_top/daw.cfg:26`）：代码里 `cobLocalPipeId = (ioPortId << 1) | (symIdDMC & 1)`，
  `cobRingPortIdx = local_3dio * 2 + cobLocalPipeId / 2`；
  若该开关为 0，`cobLocalPipeId` 改由 `symIdBA & 0x3` 决定，表里的 port 不再直接选择 ring port。
- top die 的 COB ring port = `0x40 + local_3dio * 2 + port`
  （依赖上面的 `cob_intlv_vh_seperate 1`）。
- `getV2003dIoId(addr)` 返回的是 0/1 port bit；`m_local3DioPortId` 在 `ioPortReqSchd()`
  里作为 `dst3dioChnlId` 使用。top 的 `p_io_port_cnt=1`、
  `ioReqChnlCnt = Req+Snp 子通道数 = 2`，
  因此它选的是 COB IO 侧的 0/1 内部通道（top 配置 `p_top_use_snp_channel_for_req=true`，
  Req 可复用 Snp 通道），**不是 3DIO 编号**；COB→3DIO 的绑定由
  `3Dio_link_connect` 的 `bufId` 固定。

### 5.2 Ring bridge 路径（top → bottom）

`getPaPort()`（`TDaw.cpp:3920`，top→bottom 分支在 `:3953-3963`）：

```cpp
uint32_t cobRingPortCnt     = m_coalesceBufPortList.size();
uint32_t ringPortCntPer3dio = cobRingPortCnt / m_3DioPortNum;
uint32_t n3DioIdx = get3DioPortIdx(srcId, tgtId, m_dieId, tgt_die, wrr);
// write dat: RR among multiple ring ports
m_coalesceBufPortRR.at(n3DioIdx) =
    (m_coalesceBufPortRR.at(n3DioIdx) + 1) % ringPortCntPer3dio;
uint32_t ringPortIdx = m_coalesceBufPortRR.at(n3DioIdx) + n3DioIdx * ringPortCntPer3dio;
return catChipDiePortId( m_coalesceBufPortList.at(ringPortIdx) );
```

这条路径在 2 个 ring port 之间做 RR，**不一定使用 partition 表里的 port bit**。
AIC 路径用表里的 port bit；两条路径的 ring port 可能不同，但 COB/3DIO 相同。

### 5.3 bottom → top

`getPaPort()`（`TDaw.cpp:3920`，bottom→top 分支在 `:3965-3969`）：

```cpp
idx_3dio = get3DioPortIdx(...);          // 返回 global * 2 + port
port_id_3dio = m_3DioPerBottomDiePortList.at(idx_3dio);
```

`get3DioPortIdx()`（`TDaw.cpp:3666`）在 bottom die 分支里（`:3713-3745`）：

```cpp
portPer3Dio = m_3DioPortNumPerBottomDie / m_3DioNum;  // 96 / 48 = 2
idx3Dio = idx3Dio * portPer3Dio + ioPortIdx;
```

若目标是 COB，先在 `get3DioPortIdx` 得到的 pair 向量里找与 `cobIdx` 相同的 3DIO
（HA 源来自 partition 表，SLLC 源来自 `3dio_port_by_sllcId`）。注意 `cobIdx` 不是
局部的 COB 0~7：`getCobIdxByPortId()`（`TDaw.cpp:3642`）返回
`(COB_Port_List 下标 >> 1) % m_3DioNum`，在 bottom 侧就是该 COB 对应的**全局**
3DIO idx（例如 top2 COB0 → 8），和 bottom 表的全局 idx 处于同一编号空间
（具体用哪个 pair 仍由 HA partition 表 / SLLC 表决定）。找不到时
直接把 `cobIdx` 当 3DIO（`idx3Dio = cobIdx`）、取该 pair 的 port（`ioPortIdxVec[0]`），
并**不是** RR。只有目标不是 COB（例如目标是 AIC）才按 `sel % idx3DioVec.size()` RR。
所以 bottom 侧的 port 字段是**物理 3DIO port**。

> 跨 domain 的 bottom→top 不会走这里：`getPaPort()` 先判断
> `src_domain != tgt_domain`，bottom die 会先返回 D2D SLLC port（`TDaw.cpp:3938-3944`），
> 由远端 bottom die 再上 3DIO。

### 5.4 3DIO 自己选对侧 port

`T3Dio` 在 `INTERLEAVE` 策略下分通道处理
（`parameter_base/3Dio.cfg:43` 的 `p_tgt_port_select_strategy = INTERLEAVE`；
代码在 `esl/MODEL/3DIO/src/3Dio.cpp:1237-1263`）。先看清每个 T3Dio 的 port 数
（`3Dio.cpp:235-241`）：

- bottom 侧：`96 / 48 = 2` 个 port（`m_srcSocCfg` 是 bottom die）；
- top 侧：`8 / 8 = 1` 个 port（`m_tgtSocCfg` 是 top die）。

`portSelect()` 在目标侧只有 1 个 port 时直接返回（`3Dio.cpp:1175-1177`），
所以 bottom→top 方向（目标只有 1 个 top port）不参与下面的选择；真正走
`INTERLEAVE` 分支的是 top→bottom 方向（Req/Snp 和 Rsp/Dat 都可能）：

- Req/Snp：`ioPortId = getV2003dIoId(addr)`（0/1），在两个 bottom 侧 port 中选
  （`3Dio.cpp:1244`）。
- Rsp/Dat：`ioPortId = subChnlId`；若 `m_3DioHasXbar`，再用
  `getPartitionIdFromHaPortId(tgtid, sameDomain)` +
  `getV2003dIoId(partition, topDieId, m_id)` 反查 top 表里的 port bit
  （`3Dio.cpp:1250-1263`）。12top 的 `p_3dio_has_xbar=false`
  （`parameter_base/3Dio.cfg:45`），所以直接用 `subChnlId`。
- 最后 `tgtPortId = m_3DioBottomTopPortIdMap.at(srcPortId).at(ioPortId % size)`。

---

## 6. 两个例子

以下两个例子都按 **domain0（bottom die0）本地 HA port** 计算，即 `sameDomain=true`；
跨 domain 的 partition 重映射见 §2.4。

### 例 1：HA 0x21c，top die 1 vs top die 4

```
p = (0x21c - 0x200) / 6 = 28 / 6 = 4
```

| | top die 1（group A） | top die 4（group B） |
|---|---|---|
| g / pair / half | 2 / 2 / 0 | 2 / 2 / 0 |
| A_idx | 2（偶数 → pair） | 2 |
| local 3DIO | 2 | 2 ^ 3 = 1 |
| port | 1 - 0 = 1 | 0 |
| top 表 | (1, 2, 1) | (4, 1, 0) |
| global | 0 + 2 = 2 | 24 + 1 = 25 |
| bottom 表 | (1, 2, 1) | (4, 25, 0) |
| COB ring port | 0x40 + 2*2 + 1 = 0x45 | 0x40 + 1*2 + 0 = 0x42 |
| COB | 2 | 1 |
| 物理 3DIO | 局部 2 / 全局 2 | 局部 1 / 全局 25 |

### 例 2：HA 0x230，top die 1 vs top die 4

```
p = (0x230 - 0x200) / 6 = 48 / 6 = 8
```

| | top die 1（group A） | top die 4（group B） |
|---|---|---|
| g / pair / half | 4 / 0 / 1 | 4 / 0 / 1 |
| A_idx | 0（偶数 → pair） | 0 |
| local 3DIO | 0 | 0 ^ 3 = 3 |
| port | 1 - 1 = 0 | 1 |
| top 表 | (1, 0, 0) | (4, 3, 1) |
| global | 0 + 0 = 0 | 24 + 3 = 27 |
| bottom 表 | (1, 0, 0) | (4, 27, 1) |

可以看到：对同一颗 top die，p0 与 p8 复用同一个 3DIO index，只是 port bit 相反；
本表里 top1 的 index 是 local 0，top4 是 local 3。

---

## 7. 容易踩的坑

1. **top 表与 bottom 表的 idx 不是同一个编号空间**
   - top：局部 0~7
   - bottom：每颗 bottom die 内全局 0~47
   - 关系：`global = base + local`，`base = (topDie-1)*8` 或 `(topDie-8)*8`。

2. **`n3DioIndexId` 在本配置不参与选择**
   - 12top 的 `hha_intlv_mode=4`，`getV200InterleaveInfoIPoly_level2()` 里
     `n3DioIndexId = symIdDMC & 0x1`（不是 `rand()%2`；rand 只用于 mode 3）；
   - 每个 `(partition, die)` 在 `3dio_port_by_HApartitionId` 里只有 1 个 pair；
   - `get3DioPortIdxByPartionId()` 的 `num3Dio == 1` 分支直接返回该 pair，
     `subPartitionId` 不参与选择；
   - 所以 3DIO 由地址命中的 HA（跨 domain 时为本地配对 HA）所在 partition，
     以及 top die 的 group 决定，不是另做一次随机 3DIO 选择。

3. **port 字段在 top / bottom 侧语义不同**
   - top 侧：0/1 选该 3DIO 对应的 2 个 COB ring port 之一；COB 还有
     `p_ring_port_cnt=2`、`p_io_port_cnt=1`，所以 8 个 COB 共 16 个 ring port、8 个 IO port；
     注意 top 侧 3DIO 本身只有 1 个物理 CHI port，0/1 不是它的两个 port；
   - bottom 侧：物理 3DIO port（48 个 3DIO × 2 port = 96 port）。

4. **94-HA/bottom die 的缺口**
   - `0x254`、`0x255`（及 `0x70254`、`0x70255`）不在 HHA DAW port list 里；
   - partition 14 在每颗 bottom die 上只有 4 个 HA（两颗共 8 个）；
   - 但 `portId_to_partition_map` 仍列出这两个 port，查表不会 miss。

5. **不要找 `3Dio_to_HA_mapping`**
   - 12top_2bot 的 `daw.cfg` 没有这张表；代码仍保留旧格式解析（`TDaw.cpp:2491`），
     但当前配置不走它；
   - 当前运行时以 `portId_to_partition_map` + `3dio_port_by_HApartitionId` 为准。

6. **AIC 路径与 ring bridge 路径的 ring port 可能不同**
   - AIC：`getTgtPort` → `getV200CobRingPortIdx` → 使用表里的 port bit；
   - ring bridge：`getPaPort` → `get3DioPortIdx` → 在 2 个 ring port 之间 RR；
   - 两者 COB/3DIO 相同，但具体 ring port 可能不同。

---

## 8. 一句话速记

```
同 domain：HA port 每 6 个一组 -> partition
跨 domain：先 hha_home_remote_map_list 映射到本地配对 HA，再查 partition
p 的 3DIO link = butterfly(p mod 8)，p 与 p+8 共用 link、port bit 相反
group A（top 1,2,3 / 8,9,10）：idx = A[p]，port = 1 - (p/8)
group B（top 4,5,6 / 11,12,13）：idx = A[p] ^ 3，port = p/8
global = base(topDie) + local
COB i <-> 3DIO i <-> top 局部 3DIO i；COB ring port = 0x40 + 2*i + port
```
