# 09 地址映射与交织（MSD / DAW / COC / L2Buf / DMC）

> 依据：`esl/MODEL/Utility/{TMsd.cpp,TDaw.cpp}`、`parameter_AI_bottom/{msd.cfg,daw.cfg}`、`parameter_AI_top/daw.cfg`、`CoalesceBuf.cpp`、`TL2Buf.cpp`。
> 本文给出**可直接实现为纯函数**的映射规则；所有模块共享同一份 `AddressMap`，禁止各自复制位运算。
> 12top 数值基线见 `01`；地址窗口见 `01` §6。

## 1. 解码顺序

```
decode(pa):
 1. chipAddr   = pa & (chip_addr_offset - 1)          # 1 TB
 2. 命中 MSD 窗口 → linear = chipAddr - window.base   # 窗口内偏移
 3. A512       = linear >> 9                          # 512 B 交织粒度
 4. perm       = IPoly(A512)                          # 8 位 XOR（daw.cfg 矩阵）
 5. haId, haPipId(DMC), symIdBA = DAW 字段
 6. top 侧：partition → 3DIO 链路 → COC/ring port/pipe/set/channel
 7. HHA 侧：L2 slice/set、L2Buf bank、DMC 通道
```

- `chip_addr_offset=0x10000000000`（1 TB），`daw.cfg:63`。
- `m_interleaveLogSize=9`（`TopologyAndIDMap.cfg:176`），即 512 B。
- 窗口按 `msd.cfg` 顺序匹配；第一个命中生效。

## 2. MSD 窗口

`parameter_base/msd.cfg`：

```
msd_window_cnt         = 3
msd_window_enable      = 0x3fff
msd_interleave_way_cnt = 376
base = (0x8000000000, 0xC000000000, 0x0)
size = (0x2F00000000, 0xBC0000000, 0xBC0000000)
```

| 窗口 | Base | Size | `sizeMsb` | `sizeLsb = sizeMsb - 6 + 1` | IPoly 掩码位数 |
| --- | --- | --- | --- | --- | --- |
| 0 | `0x8000000000` | `0x2F00000000` | 37 | 32 | 23 |
| 1 | `0xC000000000` | `0xBC0000000` | 35 | 30 | 21 |
| 2 | `0x0` | `0xBC0000000` | 35 | 30 | 21 |

- `sizeMsb` 是 `size-1` 的最高有效位（`TMsd.cpp:130-144`），**逐窗口**计算；不要统一取 34。
- `addrLinearize` 返回 `chipAddr - base`（`TMsd.cpp:209-224`），不返回 `localBaseAddr`；窗口 1/2 的偏移从各自 base 起算。
- `376 = 188 HA × 2 DMC`，与 `haId*2 + haPipId` 一一对应（§5）。

## 3. DAW IPoly（bit-exact）

`parameter_AI_bottom/daw.cfg:29-36` 的 8 行矩阵（行号 = 输出位，元素 = 参与异或的输入位；输入 `A = A512 & ((1<<mask)-1)`）：

```
0: 0 8 12 13 14 18 21 23
1: 1 9 13 14 15 19 22
2: 2 8 10 12 13 15 16 18 20 21
3: 3 8 9 11 12 16 17 18 19 22 23
4: 4 8 9 10 14 17 19 20 21
5: 5 9 10 11 15 18 20 21 22
6: 6 10 11 12 16 19 21 22 23
7: 7 11 12 13 17 20 22 23
```

```python
A = (linear >> 9) & ((1 << mask_bits) - 1)
perm = linear >> 9
for i, row in enumerate(rows):
    v = XOR(A[b] for b in row)
    perm = (perm & ~(1 << i)) | (v << i)
```

- 只置换低 8 位；位 8 及以上原样保留（`TDaw.cpp:461-557`）。
- `mask_bits = sizeLsb - 9`（窗口 0 为 23，窗口 1/2 为 21）。
- `daw.cfg` 的配置块**覆盖**硬编码兜底；不要使用 12 行兜底矩阵。
- `m_hhaIntlvModBits=0` → `modValue = perm`，不做额外 `%` 抽取（`TDaw.cpp:587-618`）。

## 4. HA / DMC / bank 字段

`hhaAsymNum=47`（188 = 47×4，`TDaw.cpp:1763-1776`），`hhaCntPerDie=94`：

```python
asym       = perm % 47
homeMemDie = perm & 1              # bit0
localSymHa = (perm >> 1) & 1       # bit1
symIdDMC   = (perm >> 2) & 1       # bit2 = haPipId = DMC 选择
symIdBA    = (perm >> 3) & 0xF     # bit3..6
haId       = asym*2 + localSymHa + homeMemDie*94   # 0..187
dmcChannel = haId*2 + symIdDMC                     # 0..375
```

- `haId` 是全局 HHA 编号：die0 为 0-93，die7 为 94-187。
- `haPipId` = `symIdDMC`（`TDaw.cpp:838-852`）；它同时选择 HHA 内的 DMC。
- `symIdBA` 是 DAW 的 bank 字段（zhuque 4 bit），供 HHA/COC 使用；本简化 HBM 不建模 bank/row，因此外部实现只把它用于 COC 的 `local_bank`/`local_pipe`。
- HHA ring port：`bottom.m_hhaPortList[haId]`（前 94 项为 die0 本地 `0x200-0x25f`，跳过 `0x254/0x255`；后 94 项为 die7 侧 `0x702xx`）。按 DAW 表查，不要用 `0x200+haId` 直接算；`0x702xx` 对 die0 是远端别名、对 die7 是本地端口。

## 5. TOP 侧 COC / 3DIO 映射

> 本节 `addr` 均为**原始 PA**（MSD 线性化之前的 `flit_addr`）；`linear` 只用于 §3/§4 的 DAW IPoly。

### 5.1 partition

```
ha_port = bottom.m_hhaPortList[haId]
if 请求跨 half（top 所在 half != homeMemDie）:
    mapped_port = bottom.m_hhaHomeRemoteMap[ha_port]   # hha_home_remote_map_list
    partition   = portId_to_partition_map[mapped_port]
else:
    partition   = portId_to_partition_map[ha_port]
```

- `portId_to_partition_map` 与 `hha_home_remote_map_list` 都在 bottom `daw.cfg`；按表查，不推导。
- `HApartitionNum=16`（`daw.cfg:13`）。

### 5.2 3DIO 链路与 COC

`3dio_port_by_HApartitionId` 每行给出 12 个 `(topDie, 3DioIdx, 3DioPortIdx)`。TOP die 的 DAW 解析自己的 `parameter_AI_top/daw.cfg:166-182`，其中 `3DioIdx` 是**本地 0..7**（本 half 内的 3DIO/COC 序号）；bottom 侧 `parameter_AI_bottom/daw.cfg:244-260` 的同一张表用 half 内全局链路号 0..47（第二个 half 从 0 重新开始）。

```python
local3dio, port_idx = topTable[partition][topDie]   # local3dio 0..7
coc_local      = local3dio
coc_global     = (topDie_pos - 1) * 8 + coc_local   # 0..95，与 CoalesceLog 编号一致
coc_io_port    = 0x50 + coc_local
coc_ring_port  = 2*coc_local + port_idx             # 0..15
coc_local_pipe = (symIdDMC & 1) | (port_idx << 1)   # 0..3
coc_local_bank = (symIdBA >> 2) & 1
```

- 两张表等价：`link_half = 8*(half_pos-1) + local3dio`，`half_pos` 是 top die 在 `[1-6]` 或 `[8-13]` 内的序号 1..6；因此 `link_half % 8 == local3dio`。`getV200CobSuperPipeId` 在 top DAW 上返回的是 `local3dio`（0..7），不是 bottom 的 0..47。
- `topDie_pos` 是 top die 在 `[1-6, 8-13]` 中的序号 1..12；COC 全局编号与 `log/CoalesceLog/coalesce_0_<die>_<id>` 对齐（如 die2 → 8-15，die8 → 48-55）。
- `port_idx` 同时是 COC 的 ring port 选择位与 bottom 链路端口选择位。
- 3DIO 表只用于选路；`symIdDMC` 只用于 pipe/DMC，不改变链路。

### 5.3 COC local set（mode 5）

`coalesce_buffer.cfg:55` `p_set_interleave_mode=5`，`p_local_set_cnt=64`。矩阵来自 `parameter_AI_top/daw.cfg:54-62`，输入 `A = addr >> 8`。**注意**：解析器按行序把每行赋给输出位 0..5，行首数字同时作为输入位参与 XOR（`TDaw.cpp:1607-1624`）；不要按字面行号重排：

```
0: 0 8 9 10 15 18 22 23
1: 1 8 12 13 14 18 21
2: 2 9 13 14 15 19 22
3: 4 9 10 12 13 17 18 19 20 23
4: 5 9 10 11 15 18 20 21 22
5: 6 10 11 12 16 19 21 22 23
```

```python
set = 0
for i, row in enumerate(rows):          # rows 按文件顺序，0..5
    set |= XOR(A[b] for b in row) << i  # 行首数字 b 也参与 XOR
```

### 5.4 REQ/SNP 通道

`p_top_use_snp_channel_for_req=true`，`p_channel_interleave_bit=10`，`p_xor_interleave_loop_cnt=3`；`xorStride = log2(8)+log2(4)=5`：

```python
channel = ((addr >> 10) ^ (addr >> 15) ^ (addr >> 20)) & 1
# 0 = REQ, 1 = SNP
```

（`CoalesceBuf.cpp:2765-2789`；`coalesce_buffer.cfg:46-48`。）

## 6. HHA / L2 / L2Buf

### 6.1 L2 slice 与 set

- 每 HHA 3 个 L2 slice，每 slice 512 set × 10 way × 256 B（`hha.conf:279,367-369`）。
- slice 选择：精确式为 `getDirSet(...) % 3`（`hha_common.cpp:4551`）；第一版用 `slice = global_set % 3`（`global_set` 见下，O7）。
- set：HHA 内部 hash，推荐实现：

```python
p = (linear >> 8)                 # 近似 getPipeRamAddr；不含 DMC/pipe 位
s0 = p[0] ^ p[8]  ^ p[16]
s1 = p[1] ^ p[9]  ^ p[17]
s2 = p[2] ^ p[10] ^ p[18]
s3 = p[3] ^ p[11] ^ p[19]
s4 = p[4] ^ p[12]
s5 = p[5] ^ p[13]
s6 = p[6] ^ p[14]
s7 = p[7] ^ p[15]
local_set = s0..s7                # 0..255
global_set = local_set*2 + haPipId  # 0..511
```

- 该式来自 `hha_common.cpp:4360-4385` 的 normal 分支；`getPipeRamAddr` 的精确 pipe 位剔除涉及 PG 配置，作为 **O7** 待确认。af01 命中率 0.018%，set 细节对总量影响很小；若需逐位对齐，按 `getDirSet` 复刻。
- `way`：10-way LRU；`sector`：4×64 B，`p_sectorCacheEn=true`。

### 6.2 L2Buf bank（bit-exact）

`L2Buf.csv`：`bank_cnt=8`、`bank_group_cnt=2`、`bank_frequency_ratio=3`、`bank_intlv_correlate_pq_en=true`。`peekAddrBank`（`TL2Buf.cpp:2472-2505`）：

```python
offset = addr & 0x1FF
x = ((addr >> 10) << 3) | ((addr >> 6) & 0x7)
pq  = (addr >> 9) & 1
b0  = x[0]^x[2]^x[4]^x[6]^x[8]^x[10]
b1  = x[1]^x[3]^x[5]^x[7]^x[9]^x[11]
bank = pq*4 + (b0 | (b1 << 1))     # 0..7
```

- 每 bank 64 B、每 3 个 L2Buf 周期一次访问（`06` §4.1）。
- L2Buf 不做 tag；tag 在 HHA。

### 6.3 HBM 通道

```
channel = haId*2 + haPipId     # 0..375
```

- 与 MSD `376` way 对齐；不需要在 HHA 内再做 `%376`。
- 256 B 行内不再区分 bank/row（`08`）。

## 7. 自检（不依赖任何缺失工具）

1. **范围**：`haId ∈ [0,187]`、`dmcChannel ∈ [0,375]`、`coc_local ∈ [0,7]`、`coc_ring_port ∈ [0,15]`、`set ∈ [0,63]`。
2. **af01 分布**：对 423,360 个读地址（120 block × 3528，步长 512 B）计算：
   - 每个 HHA 命中 2251-2252 次（本文公式实测 min=2251, max=2252）；
   - 每个 DMC 1125-1126 次；
   - 若分布明显偏斜，先检查 IPoly 矩阵是否误用了 12 行兜底/`mask_bits` 是否取错。
3. **单地址锚点**（`pa=0x90c0000000`，窗口 0）：按本文公式：
   - `linear=0x10c0000000`，`A512=0x8600000`，`perm=0x860009f`；
   - `asym=23`，`homeMemDie=1`，`localSymHa=1`，`symIdDMC=1`，`symIdBA=3`；
   - `haId=141`，`dmcChannel=283`；COC `set=28`、`channel=0`。
   - 该锚点用于单元测试的**公式自洽性**；若与 ESL `IntlvLog` 的单地址结果不同，以 ESL 为准并更新本文（O7）。
4. **守恒**：同一 `pa` 在 AIC、COC、3DIO、HHA、L2Buf、DMC 各层解码出的 `haId/dmcChannel` 必须一致；trace 中随机抽 1000 条比对。

## 8. 源码/配置索引

- `esl/MODEL/Utility/TMsd.cpp:110-235`；`TMsd.hpp`
- `esl/MODEL/Utility/TDaw.cpp:280-388,418-557,587-618,779-927,1030-1190,1755-1782,2240-2295,3755-3805`
- `esl/MODEL/TOP_DIE/COALESCE_BUFFER/src/CoalesceBuf.cpp:2611-2620,2705-2789`
- `esl/MODEL/L2Buffer/src/TL2Buf.cpp:2472-2505`；`src/TL2Config.cpp:33-70`
- `esl/MODEL/MATA/hha_common.cpp:3994-4110,4171-4400`
- `parameter_base/msd.cfg:4-18`
- `parameter_AI_bottom/daw.cfg:7-63,240-332`
- `parameter_AI_top/daw.cfg:28-67,160-182`
- `parameter_AI_top/coalesce_buffer.cfg:46-56,100-106`
- `log/IntlvLog/Topdie_*_intlv_state.txt`、`Botdie_*_intlv_state.txt`（分布口径）
