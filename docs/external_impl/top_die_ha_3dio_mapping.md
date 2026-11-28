# Top Die 请求的 HA → 3DIO 映射规则

> 适用配置：`export_david_mp_32c_2domain_david_V200_UTDIE_2DIE_13T` 的运行时参数
> （`test_h04_nofc_nocbusy/.../parameter_AI_top|bottom`）。
> 结论基于 `parameter_AI_top/daw.cfg`、`parameter_AI_bottom/daw.cfg` 与 `MODEL/Utility/TDaw.cpp`。

---

## 0. 一句话总结

当前 partition 表是**两级映射**：

```
HA port  --(每 6 个 port 一组)-->  partition p (0~15)
partition p --(butterfly 排列)-->  (3DIO idx, port)
```

- **HA → partition**：`p = ((ha_port & 0xffff) - 0x200) / 6`，6 个连续 HA port 一个 partition。
- **partition → 3DIO idx**：不是连续映射，而是一个 **butterfly 排列**；`p` 与 `p+8` 复用同一条 3DIO link，用 port bit 区分。
- **top die 用局部 3DIO idx 0~7**，**bottom die 用全局 3DIO idx 0~47**，二者差一个 `base(topDie)`。
- **源 AI core 不影响 3DIO 选择**：同一 top die 上不同 AIC 访问同一地址，走同一条 3DIO。

---

## 1. 数据来源

运行时真正生效的是这两个文件：

| 文件 | 关键表 |
|---|---|
| `parameter_AI_top/daw.cfg` | `3dio_port_by_HApartitionId`（局部 idx 0~7） |
| `parameter_AI_bottom/daw.cfg` | `portId_to_partition_map`、`3dio_port_by_HApartitionId`（全局 idx 0~47）、`d2dsllc_port_by_partitionId`、`3Dio_link_connect` |

> 注意：export 目录里的 `3Dio_to_HA_mapping` 是另一套旧拓扑（2 个 3DIO、8 个 port），
> **当前运行时没有使用它**。当前运行时用的是 `portId_to_partition_map` + `3dio_port_by_HApartitionId`。

代码解析位置：

| 表 / 配置 | 解析代码 |
|---|---|
| `portId_to_partition_map` | `TDaw.cpp:2124` → `m_portIdToPartitionMap` |
| `3dio_port_by_HApartitionId` | `TDaw.cpp:2028` → `m_3DioPortSelectByPartitionIdList` |
| `d2dsllc_port_by_partitionId` | `TDaw.cpp:2064` → `m_d2dsllcPortSelectByPartitionIdList` |
| `3Dio_link_connect` | `TDaw.cpp:1852` → `m_3DioConnectInfoList` |
| `HApartitionNum` | `TDaw.cpp`（`m_partitionNum`） |

消费路径：

| 函数 | 作用 |
|---|---|
| `getPartitionIdFromHaPortId()` `TDaw.cpp:1053` | HA port → partition |
| `get3DioPortIdxByPartionId()` `TDaw.cpp:3588` | partition + die → (3DIO idx, port) |
| `getV200InterleaveInfoRand()` `TDaw.cpp:843` | 地址 → HA / partition / 3DIO / COB |
| `getV200CobRingPortIdx()` `TDaw.cpp:950` | 地址 → COB ring port |
| `getTgtPort()` `TDaw.cpp:2757` | AIC 请求的 `flit_tgtid` |
| `get3DioPortIdx()` `TDaw.cpp:3501` | ring bridge 的 3DIO 选择 |
| `getPaPort()` `TDaw.cpp:3800` 附近 | top→bottom / bottom→top 的端口选择 |

---

## 2. 第一层：HA port → partition

### 2.1 规则

```
partition = ((ha_port & 0xffff) - 0x200) / 6
```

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

验证：`portId_to_partition_map` 中 192 个 HA port 全部满足上式，0 个例外。

### 2.2 两个细节

1. **0x70000 前缀是 die/chip id**，不是 HA 编号的一部分。
   `getPartitionIdFromPortId()` 会先 `cvtDiePortId()` 去掉 chip 位（`TDaw.cpp:3344`），
   所以 0x200 和 0x70200 落在同一个 partition。

2. **当前是 94-HA 配置**：HHA DAW port list 里少了 `0x254`、`0x255`
   （对应 `0x70254`、`0x70255`），所以：
   - partition 14 实际只有 4 个 HA（0x256 ~ 0x259）；
   - partition 15 有 6 个 HA（0x25a ~ 0x25f）；
   - 但 `portId_to_partition_map` 里仍然列出了 0x254/0x255，查表不会 miss。

### 2.3 HHA DAW port list

`parameter_AI_bottom/daw.cfg:18` 的 `Cube_DAW_entry (HHA, ...)` 定义了 188 个 HA port：

- bottom die 0：`0x200 ~ 0x25f`（去掉 0x254/0x255，共 94 个）
- bottom die 7：`0x70200 ~ 0x7025f`（去掉 0x70254/0x70255，共 94 个）

`m_hhaNum = m_devCnt = 188`，`m_portCntPerDev = 1`，所以
**HA id i → `m_hhaPortList[i]`**，即 port list 顺序就是 HA id 顺序。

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

### 3.3 排列的由来（d2dsllc 表）

`parameter_AI_bottom/daw.cfg:538` 的 `d2dsllc_port_by_partitionId` 是这张表的源头。
每个 partition 有 6 个三元组 `(3DIO idx, SLLC0, SLLC1)`，对应 6 个 top die：

```
p0: (0,0,2) (8,0,2) (16,0,2) (27,0,2) (35,0,2) (43,0,2)
p1: (7,0,2) (15,0,2) (23,0,2) (28,0,2) (36,0,2) (44,0,2)
p2: (1,4,6) (9,4,6) (17,4,6) (26,4,6) (34,4,6) (42,4,6)
...
p8: (0,16,18) (8,16,18) (16,16,18) (27,16,18) (35,16,18) (43,16,18)
...
```

规律：

- 6 个 top die 的 base 是 `0,8,16,24,32,40`。
- 对 `p mod 8`，local idx 的排列是：
  - group A（top die 1,2,3 / 8,9,10）：`[0,7,1,6,2,5,3,4]`
  - group B（top die 4,5,6 / 11,12,13）：`[3,4,2,5,1,6,0,7] = A ^ 3`
- `p0~7` 与 `p8~15` 的 3DIO idx 完全相同，只是 SLLC port 范围从 `0~14` 变成 `16~30`，
  对应 port bit 从 `1` 变成 `0`（group A），group B 则相反。

可以理解为：

```
4 个 SLLC port group  <->  4 对 3DIO link
group 0 (SLLC 0-2)   -> link pair (0,7)
group 1 (SLLC 4-6)   -> link pair (1,6)
group 2 (SLLC 8-10)  -> link pair (2,5)
group 3 (SLLC 12-14) -> link pair (3,4)

偶数 partition -> 低 link；奇数 partition -> 高 link
```

group B 的 link pair 镜像（`^3`），对应 bottom die 另一半的物理走线镜像。

---

## 4. 第三层：top 局部 idx vs bottom 全局 idx

### 4.1 编号空间

| 侧 | 3DIO 数量 | port 数 | 表里的 idx | port 字段含义 |
|---|---|---|---|---|
| top die | 8 | 8（1 port/3DIO） | **局部 0~7** | COB ring port / pipe 选择器 |
| bottom die | 48 | 96（2 port/3DIO） | **全局 0~47** | 物理 3DIO port（0/1） |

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

`parameter_AI_bottom/daw.cfg:102` 起：

```
3Dio_link_connect 0 0  1 0 0 0   // bottom 0  global 0  -> top 1 local 0, COB 0
3Dio_link_connect 0 1  1 1 1 0   // bottom 0  global 1  -> top 1 local 1, COB 1
...
3Dio_link_connect 0 47 6 7 7 0   // bottom 0  global 47 -> top 6 local 7, COB 7
3Dio_link_connect 7 0  8 0 0 0   // bottom 7  global 0  -> top 8 local 0, COB 0
...
```

字段：`srcDie srcIo tgtDie tgtIo bufId bufPort`。

规律：

- `srcIo = global 3DIO idx`
- `tgtIo = local 3DIO idx`
- `bufId = local 3DIO idx`
- 所以 **COB i ↔ 3DIO i ↔ top port i**，1:1 固定连线。

### 4.4 COB 与 3DIO 的物理连接

`SoC_MD::initial3Dio()`（`SoC_MP_1982/src/SoC_MD.cpp:891`）：

- top→bottom：3DIO 的 top 侧 port 接 `m_coalesceBufList[bufId]` 的 `IO_PORT`；
- bottom→top：3DIO 的 bottom 侧 port 接 bottom die 的 ring scheduler bridge。

本模型里 `MUX_3DIO` 实际是注释掉的（`SoC_MD.cpp:871`），COB 直连 3DIO。

---

## 5. 请求路径与代码落点

### 5.1 AIC 请求（top → bottom）

```
AIC core
  └─ ChiWrapper 调 DAW getTgtPort(addr, ..., dawBypassType)
       └─ getTgtPort()  TDaw.cpp:2757
            ├─ 选 DAW entry（NO_BYPASS 时跳过 3DIO，选 COALESCE_BUFFER）
            └─ ha_position_aware == true：
                 coaRingPortIdx = getV200CobRingPortIdx(addr)   TDaw.cpp:950
                 tgtid = m_coalesceBufPortList[coaRingPortIdx]  (0x40 ~ 0x4f)
  └─ top ring 按 tgtid 路由到对应 COB ring port
       └─ COB decoder:
            m_local3DioPortId = getV2003dIoId(addr)             CoalesceBufDecoder.cpp:155
       └─ ioPortReqSchd() 按 m_local3DioPortId 发到 COB IO port
            └─ COB IO port 固定连到 3DIO（COB i ↔ 3DIO i）
```

关键点：

- `getTgtPort()` 的 haPosAware 分支（`TDaw.cpp:2772`）**完全不看 `srcId`**，
  所以源 AI core 不影响 3DIO 选择。
- `getV200CobRingPortIdx()` 内部：
  `getV200InterleaveInfoRand()`（`TDaw.cpp:843`）
  → HA → partition → `get3DioPortIdxByPartionId()`（`TDaw.cpp:3588`）
  → `cobRingPortIdx = local_3dio * ringPortCntPer3dio + port`。
- 本用例 `m_coalesceBufPortList.size() = 16`，`m_3DioNum = 8`，
  所以 `ringPortCntPer3dio = 2`，`cobRingPortIdx = local_3dio * 2 + port`。
- COB ring port = `0x40 + local_3dio * 2 + port`。

### 5.2 Ring bridge 请求（top → bottom）

`getPaPort()`（`TDaw.cpp:3800` 附近）：

```cpp
n3DioIdx = get3DioPortIdx(...);
ringPortIdx = m_coalesceBufPortRR[n3DioIdx] + n3DioIdx * ringPortCntPer3dio;
return m_coalesceBufPortList[ringPortIdx];
```

这条路径在 2 个 ring port 之间做 RR，**不一定使用 partition 表里的 port bit**。
AIC 路径用表里的 port bit；两条路径的 ring port 可能不同，但 COB/3DIO 相同。

### 5.3 bottom → top

`getPaPort()`：

```cpp
idx_3dio = get3DioPortIdx(...);          // 返回 global * 2 + port
port_id_3dio = m_3DioPerBottomDiePortList[idx_3dio];
```

`get3DioPortIdx()` 在 bottom die 分支里：

```cpp
portPer3Dio = m_3DioPortNumPerBottomDie / m_3DioNum;  // 96 / 48 = 2
idx3Dio = idx3Dio * portPer3Dio + ioPortIdx;
```

所以 bottom 侧的 port 字段是**物理 3DIO port**。

### 5.4 3DIO 自己选 bottom 侧 port

`T3Dio` 在 `INTERLEAVE` 策略下：

```cpp
ioPortId = m_tgtSocCfg.m_pDaw->getV2003dIoId(addr);   // 3Dio.cpp:1241
tgtPortId = m_3DioBottomTopPortIdMap[srcPortId][ioPortId % ...];
```

---

## 6. 两个例子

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

可以看到：**p0 与 p8 复用同一条 3DIO link（local 0），只是 port bit 相反**。

---

## 7. 容易踩的坑

1. **top 表与 bottom 表的 idx 不是同一个编号空间**
   - top：局部 0~7
   - bottom：全局 0~47
   - 关系：`global = base + local`，`base = (topDie-1)*8` 或 `(topDie-8)*8`。

2. **`n3DioIndexId = rand()%2` 在本配置被忽略**
   - 每个 `(partition, die)` 在 `3dio_port_by_HApartitionId` 里只有 1 个 pair；
   - `get3DioPortIdxByPartionId()` 的 `num3Dio == 1` 分支直接返回该 pair，
     `subPartitionId` 不参与选择；
   - 所以 3DIO 由“随机选到的 HA 所在 partition”决定，不是另做一次随机 3DIO 选择。

3. **port 字段在 top / bottom 侧语义不同**
   - top 侧：COB ring port / pipe 选择器（`p_ring_port_cnt = 2`，`p_io_port_cnt = 1`）；
   - bottom 侧：物理 3DIO port（48 个 3DIO × 2 port = 96 port）。

4. **94-HA 配置的缺口**
   - `0x254`、`0x255`（及 `0x70254`、`0x70255`）不在 HHA DAW port list 里；
   - partition 14 实际只有 4 个 HA；
   - 但 partition 表仍列出这两个 port，查表不会 miss。

5. **export 里的 `3Dio_to_HA_mapping` 不是当前运行时映射**
   - 那是旧拓扑（2 个 3DIO、8 个 port）的表示；
   - 当前运行时以 `portId_to_partition_map` + `3dio_port_by_HApartitionId` 为准。

6. **AIC 路径与 ring bridge 路径的 ring port 可能不同**
   - AIC：`getTgtPort` → `getV200CobRingPortIdx` → 使用表里的 port bit；
   - ring bridge：`getPaPort` → `get3DioPortIdx` → 在 2 个 ring port 之间 RR；
   - 两者 COB/3DIO 相同，但具体 ring port 可能不同。

---

## 8. 一句话速记

```
HA port 每 6 个一组 -> partition
p 的 3DIO link = butterfly(p mod 8)，p 与 p+8 共用 link、port bit 相反
group A（top 1,2,3 / 8,9,10）：idx = A[p]，port = 1 - (p/8)
group B（top 4,5,6 / 11,12,13）：idx = A[p] ^ 3，port = p/8
global = base(topDie) + local
COB i <-> 3DIO i <-> top port i
```
