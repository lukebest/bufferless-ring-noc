# 1×1 Block 6H8V Ring 网络拓扑与组件微架构交接文档

> 本文描述当前项目的单 Reticle、单 Block、6×8 AIC 网络。
> 基线为 2026-10-18 工作区源码，提交 `52db25484`。本文说明网络拓扑与组件存储结构。

## 1 一句话建立整体心智模型

这是一个 **单 Block 内的 6 行 × 8 列、共 48 个 AIC 的二维 Ring 网络**。
每行有一条水平 H ring，每列有一条垂直 V ring；每个 AIC 同时挂接所在行、列的两条
ring，每个 H/V 交叉点另有一个 InnerSwitch。普通 ring-aware XY 单播在同行时沿 H
直达、同列时沿 V 直达，行列都不同时先 H 后 V，通过 InnerSwitch 完成换环。

```text
1 个 Reticle / UMA
└── B00：唯一的 Block，6H × 8V，48 个共享 AIC
    ├── DATA 平面：6 条 H ring + 8 条 V ring + 48 个 InnerSwitch
    └── REQ  平面：6 条 H ring + 8 条 V ring + 48 个 InnerSwitch

每个 AIC、每个 channel：
    H attachment：E / W 两个 tap，各有一个发送 FIFO
    V attachment：S / N 两个 tap，各有一个发送 FIFO
    四个 tap 共用一个接收 FIFO，之后进入 SRAM staging

每个 InnerSwitch、每个 channel：
    四个共享 ring 接点 → 四条独立四级输入流水线 → 四个方向主 FIFO

本网络没有相邻 Block，因此没有跨 Block OuterSwitch 对象。
```

![图 1：单 Block 6H8V DATA 平面完整 slot 拓扑](current_v2_6h8v_topology.png)

图 1 是物理结构图；可用 [SVG](current_v2_6h8v_topology.svg) 放大检查 slot 编号，
用 [实例化数据](current_v2_6h8v_topology_data.json) 核对连接。
图中的 `4B/4R` 表示四个方向 buffer、四个 ring 接点，不表示 FIFO 深度为 4。
流水线的具体结构以本文第 5 节和 [InnerSwitch 流水线说明](../../docs/inner_switch_pipeline.md) 为准。

### 1.1 本文配置边界

| 类别 | 本文采用的配置 | 含义 |
|---|---|---|
| Reticle 网格 | `--width 1 --height 1` | 全网只有一个 Reticle |
| Block 划分 | `--blocks-per-reticle 1x1` | 该 Reticle 只有 B00 |
| AIC 尺寸 | `--reticle-shape 6x8` | 6 行、8 列、48 AIC |
| 具体拓扑版本 | `ReticleTopologyVersion::V2_6H8V` | 由 CLI 配置选择 |
| 示例业务 | `--traffic all_to_all_sustained` | 持续均匀随机目的单播 |
| attachment 路由 | `--unicast-routing ring-aware` | 同行 H、同列 V，其余按转向次序选择 |
| 转向顺序 | `--unicast-turn-order xy` | 优先 H→V |
| 产生方式 | `--unicast-generation-mode paced` | 按全局 AIC 编号错相的确定性产生节拍 |
| source 注入 | `--source-injection-mode multi-tap` | 当前默认；各 tap 可独立注入 |
| iTag | `--itag false` | 当前默认关闭 |
| 故障 | node/ring/bridge fault rate 均为 0 | 主路径按无故障网络说明 |
| starvation | `--starve 8` | CLI 默认，覆盖 InnerSwitch 类的静态初值 |
| 包长、频率 | 64 B、2 GHz | 带宽换算口径；buffer 深度仍以 packet entry 计 |


本文显式选用 sustained 单播便于解释路径；不传 `--traffic` 时，CLI 默认业务是
`all-gather`。不同业务共享物理 ring 结构，但广播复制、集合通信调度及 mixed-radix
端点流水线有各自规则，不应套用普通单播的全部生命周期。

## 2 一个 Block 如何组成 6×8 AIC 阵列

`add_uma(..., V2_6H8V)` 只创建坐标为 `(0,0)` 的 B00。每条 H ring 的 layout 有
8 个 AIC，每条 V ring 的 layout 有 6 个 AIC。
`Block::init_devices()` 将 H(row,column) 与 V(column,row) 配对为同一个 AIC，
因此共有 48 个 AIC，而不是将两套 attachment 相加得到 96 个。

| 全局行 / H ring | AIC 编号 | 对应 V ring |
|---|---|---|
| 0 / H0 | A00–A07 | V0–V7 |
| 1 / H1 | A08–A15 | V0–V7 |
| 2 / H2 | A16–A23 | V0–V7 |
| 3 / H3 | A24–A31 | V0–V7 |
| 4 / H4 | A32–A39 | V0–V7 |
| 5 / H5 | A40–A47 | V0–V7 |

```text
row = core_id / 8          // 整数除法，范围 0–5
col = core_id % 8          // 范围 0–7
core_id = row * 8 + col
block_x = block_y = 0
```

在本文的单 Block 范围内，图中的 A00–A47 就对应真实 `AICore::core_id=0–47`，
也对应全局行优先编号，不存在四 Block 模式中本地 core_id 重复的问题。

### 2.1 “6H8V”与 `Ring` 对象数量

| 统计范围 | H `Ring` | V `Ring` | 合计 |
|---|---:|---:|---:|
| DATA | 6 | 8 | 14 |
| REQ | 6 | 8 | 14 |
| DATA+REQ | 12 | 16 | 28 |

每个 `Ring` 是一个闭合的循环槽数组，内部包含两个镜像 half-ring lane。
E/W 或 S/N 不是两个独立 `Ring` 对象。与四 Block 拓扑不同，这里的一条 H 或 V
逻辑轴完整位于一个 `Ring` 中，无需用 OuterSwitch 拼接局部 ring。

代码为 DATA、REQ 各实例化一套网络。普通 all-to-all 在 `DATA_CHANNEL=0` 传输，
REQ 平面在该业务下不承载报文。虽然还定义了 `RESP_CHANNEL=2`，但当前
`default_paddings` 只有两个 channel，因此没有第三套 RESP ring 平面。

## 3 一个 Ring 的具体结构

每个逻辑 slot 对应节点类型信息以及一个 `std::optional<Packet>`，最多保存一个 packet。
无故障 ring 每周期末统一旋转一格，packet 沿 slot 下标递增方向前进，末尾回到 0。
正、反两条 lane 的几何方向相反，但它们在数组中的运动方向都是下标递增。

### 3.1 H ring：50 slots

一条 H ring 的逻辑 layout 是 8 组 `AIC, InnerSwitch`，共 16 个逻辑节点。
H padding 为 `{device_device=2, device_switch=0, switch_device=1}`。
相邻两组之间共有 7 个 InnerSwitch→AIC 边界，正向各插入一个 register slot，
反向 lane 镜像复制；末尾不额外插入这类 padding。

| slot 类型 | 每条 H ring 数量 | 说明 |
|---|---:|---|
| AIC attachment | 16 | 8 AIC × 两个 tap |
| InnerSwitch attachment | 16 | 8 个交叉点 × 两个 H 接点 |
| Padding/register | 14 | 正向 7 个、反向 7 个 |
| `OUTER_SWITCH` 类型 slot | 4 | 保留的边界回转槽位 |
| **合计** | **50** | 编号 0–49 |

### 3.2 V ring：58 slots

一条 V ring 的 layout 是 6 组 `AIC, InnerSwitch`，共 12 个逻辑节点。
V padding 为 `{device_device=4, device_switch=0, switch_device=3}`。
5 个 InnerSwitch→AIC 边界各插入 3 个正向 register slot，再镜像到反向 lane。

| slot 类型 | 每条 V ring 数量 | 说明 |
|---|---:|---|
| AIC attachment | 12 | 6 AIC × 两个 tap |
| InnerSwitch attachment | 12 | 6 个交叉点 × 两个 V 接点 |
| Padding/register | 30 | 正向 15 个、反向 15 个 |
| `OUTER_SWITCH` 类型 slot | 4 | 保留的边界回转槽位 |
| **合计** | **58** | 编号 0–57 |

### 3.3 DATA 平面的 slot 总数与编号公式

```text
DATA ring slots = 6 × 50 + 8 × 58 = 764
                = 192 AIC + 192 InnerSwitch + 324 register + 56 outer
DATA + REQ ring slots = 1,528
```

对行列坐标 `(row,col)`，四个 AIC tap 和同一交叉点的四个 InnerSwitch 接点为：

| 接点 | H ring 编号 | H slot | V ring 编号 | V slot |
|---|---|---|---|---|
| AIC 正向 | `Hrow` | `2 + 3×col`，E | `Vcol` | `2 + 5×row`，S |
| AIC 反向 | `Hrow` | `49 − 3×col`，W | `Vcol` | `57 − 5×row`，N |
| InnerSwitch 正向 | `Hrow` | `3 + 3×col`，WE | `Vcol` | `3 + 5×row`，NS |
| InnerSwitch 反向 | `Hrow` | `48 − 3×col`，EW | `Vcol` | `56 − 5×row`，SN |

H ring 的 outer slots 是 `0、1、25、26`，V ring 是 `0、1、29、30`。
padding/register slot 是实际占用传播周期的单 packet 槽位，不是 FIFO；已经包含在
764 个 ring slots 中，不能再加一次容量。

## 4 AIC 与网络接口：四个发送 FIFO、一个共享接收 FIFO

每个 AIC、每个 channel 有一个 `RingConnection`，包含 H、V 两个 attachment。
每个 attachment 有 node0、node1 两个 tap，各自带一个发送 FIFO。

| tap 顺序 | 方向 | API |
|---|---|---|
| H node0 | E，West→East | `get_horizontal_west_to_east_slot()` |
| H node1 | W，East→West | `get_horizontal_east_to_west_slot()` |
| V node0 | S，North→South | `get_vertical_north_to_south_slot()` |
| V node1 | N，South→North | `get_vertical_south_to_north_slot()` |

### 4.1 发送侧

```text
逻辑请求产生 → 选择源 H/V attachment 与正反 tap
    → 选定方向的 source FIFO（默认深度 4）
    → 对应 ring slot 可用时注入
```

默认 `SEND_BUF_SIZE=4`，所以每个 AIC、每个 channel 的发送总容量为 `4×4=16`
packets；DATA 平面共有 192 条发送 FIFO、768 个 packet entries。
一次请求绑定一个具体 FIFO；该 FIFO 满时不能借用其他方向的空位。

当前默认 `multi-tap` 允许四个 FIFO 的队首分别注入各自空闲 slot，单个 AIC 一周期
最多注入 4 个普通 packet。这个上限描述积压队列的服务能力；持续单播生成器仍然
每核每周期最多产生一个新逻辑请求，不能把“4 tap”写成生成速率 4 packets/core/cycle。

可选 `single-port-rr` 将普通 packet 限制为每 AIC、每 channel 每周期最多一个，
在 E、W、S、N 四个 FIFO 的可服务队首间轮转。它不改变四个 FIFO 的数量或深度。
广播 root 使用各自的成组或方向调度分支，其注入规则需结合具体广播模式解释。

被选 FIFO 满时，生成器保留每 AIC 至多一个 `pending_unicast` 目的请求，之后优先重试。
它尚未成为 Packet，不是额外的 packet FIFO。当前 outstanding admission limit 被禁用；
`outstanding_packets` 仍用于记账，但不会以旧的 256 阈值拒绝 admission。

### 4.2 接收侧

```text
H/V 四个目的 tap
    → 共享 receive FIFO（默认深度 10）
    → 每周期最多搬运 2 包
    → SRAM staging（深度 10）
    → 下一次 operate 开始时交付到 last_received
```

四个 tap 可在同周期各接收一包，只要共享 FIFO 仍有空间；接收扫描起点随成功接收推进。
因此下环的瞬时上限是 4 packets/cycle，而 receive→SRAM 的持续搬运能力是
`DEVICE_RECV_CAPABILITY=2`。receive FIFO 满时，报文保留在 ring 上，随旋转继续前进并重试。

普通单播路径每周期先清空 SRAM，再最多搬入 2 包，所以正常执行下周期末 SRAM 占用
最多为 2；深度 10 是物理配置，不是每拍的实际占用。`last_received` 是软件交付 vector，
不计为独立固定深度网络存储。

## 5 InnerSwitch：四方向换环、四级流水线与主 FIFO

每个 channel 在全部 `6×8=48` 个 H/V 交叉点各创建一个 InnerSwitch。
DATA 有 48 个，DATA+REQ 共 96 个。AIC 与 InnerSwitch 是独立对象，不能把它们视为
同一个 mesh router。

### 5.1 四个共享 ring slots 与八条换环映射

一个 InnerSwitch 连接 H-WE、H-EW、V-NS、V-SN 四个 ring slots。
每个 H 输入可以转向两个 V 输出，每个 V 输入可以转向两个 H 输出，形成四条 H→V
和四条 V→H 有向连接。报文也可以保留在原 ring slot，继续沿原 ring 旋转。

这四个接点已经计入 ring-slot 总数；switch 的 FIFO 和流水线才是额外存储。

### 5.2 四条输入流水线与四个输出主 FIFO

**当前实现有真实、可停顿、会占用 packet 存储的四级流水线。** 每个物理 ring 输入
各有一条，流水线按输入划分，主 FIFO 按输出方向划分：

| 输入流水线 | 级数 / 容量 | 可选主 FIFO |
|---|---|---|
| H-WE 输入 | 4 级，每级 1 包 | `ns_buffer` 或 `sn_buffer` |
| H-EW 输入 | 4 级，每级 1 包 | `ns_buffer` 或 `sn_buffer` |
| V-NS 输入 | 4 级，每级 1 包 | `we_buffer` 或 `ew_buffer` |
| V-SN 输入 | 4 级，每级 1 包 | `we_buffer` 或 `ew_buffer` |

| 主 FIFO | 目标 lane | 默认 normal 水位 | 默认 extended 区 | 默认物理总深度 |
|---|---|---:|---:|---:|
| `ns_buffer` | V North→South | 5 | 2 | 7 |
| `sn_buffer` | V South→North | 5 | 2 | 7 |
| `we_buffer` | H West→East | 5 | 2 | 7 |
| `ew_buffer` | H East→West | 5 | 2 | 7 |

normal 5 和 extended 2 是同一个 `Buffer<Packet>(7)` 的准入策略，不是两个串联 FIFO。
每个 InnerSwitch 具有 `4×7=28` 个主 FIFO entries，加上 `4×4=16` 个流水线 slots，
共 **44 个额外 packet 存储位置**。DATA 平面合计 1,344 个主 FIFO entries 和
768 个流水线 slots。

报文进入 stage 0 时保存选定的输出 FIFO。不同输入可同拍进入各自流水线，后续也可能
汇入同一个主 FIFO；不会为每种输入输出组合再各建一条独立流水线。

### 5.3 无背压时序与停顿

| 周期 | 在周期 t 离开源 ring 的报文位置 |
|---|---|
| t | 输入流水线 stage 0 |
| t+1 | stage 1 |
| t+2 | stage 2 |
| t+3 | stage 3 |
| t+4 | 进入选定主 FIFO；设置 `ready_cycle=t+5` |
| t+5 | 最早可以离开主 FIFO，进入目标 ring |

每周期先推进已有流水线，按末级到首级处理；一个 packet 一拍最多跨越一个级间边界。
末级遇到主 FIFO 满则停留，阻塞可逐级传回入口。主 FIFO 的 packet 至少驻留一拍，
不能在 t+4 当拍穿透到目标 ring。因此最小换环驻留是 **4 级流水线 + 1 拍主 FIFO = 5 cycles**，
拥塞时会更长。

物理主 FIFO 满并不等于 ring 入口必然立即拒绝：满足路由/admission 条件且 stage 0 空闲时，
报文仍可进入流水线，在末级等待主 FIFO 空位。主 FIFO 入队处始终检查物理容量，
不会因流水线存在而超过深度 7。

参考文档的历史模型只在最终 latency 上补加每次换环 4 cycles；当前模型已经让报文
实际经过流水线，**不能再额外加 `switches×4`**，也不能漏计这 16 个流水线 slots。

## 6 单 Block 边界：保留 outer slots，没有 OuterSwitch 对象

`Network::init_outer_switches()` 只在实际相邻 Block 之间构造交换器。
本配置只有 B00，所以 DATA 和 REQ 的跨 Block OuterSwitch 数量都是 0，
也没有 `buf0/buf1` U-turn FIFO。

每条 ring 仍保留 4 个 `OUTER_SWITCH` 类型 slot，它们属于循环槽数组：

```text
H ring 右端：... → n24 → n25 → n26 → n27 → ...
H ring 左端：... → n49 → n0  → n1  → n2  → ...
V ring 下端：... → n28 → n29 → n30 → n31 → ...
V ring 上端：... → n57 → n0  → n1  → n2  → ...
```

没有相邻 Block 时，报文直接随 ring 旋转经过这些槽位并进入反向 lane。
这种边界回转不经过独立的 OuterSwitch 仲裁，也不占用 U-turn FIFO。
因此，DATA 中 **56 个 outer 类型 slot、0 个 OuterSwitch 对象、0 条 U-turn FIFO**
是三个不同且同时成立的数量。

## 7 ring-aware XY 路由如何选择实际路径

对源 `(rs,cs)`、目的 `(rd,cd)`，无故障主路径如下：

| 关系 | 源 attachment → 目的 attachment | 正常换环位置 / 次数 |
|---|---|---|
| 同行，`rs=rd` | H→H | 同一条 H ring，0 次 |
| 同列，`cs=cd` | V→V | 同一条 V ring，0 次 |
| 行列都不同 | H→V | `Hrs × Vcd` 交叉点，1 次 |

对任意一个源，其余 47 个目的可分为 7 个同行、5 个同列、35 个行列均不同。
因此，正常 XY 路径的类别为 7 条 H→H、5 条 V→V、35 条 H→V；这是按拓扑与
路由规则计算的分类，不是某次负载实验的吞吐或实测路径统计。

attachment 决定以后，再比较两个源 tap 到目的或合法 crossing 的前向 ring distance。
距离相等时稳定选择 node0，即 H 的 E tap 或 V 的 S tap。InnerSwitch 还会比较目标
ring 两个输出方向到目的 tap 的距离；它不是只依据平面图上的曼哈顿距离选方向。

`--unicast-turn-order yx` 会把行列均不同的首选改为 V→H；同一行、同一列仍优先直达。
故障时还存在 attachment fallback 和多次换环路径，不能把本节的 0/1 次推广到故障配置。

## 8 一个模拟周期中组件的执行顺序

普通 all-to-all 的 `Network::update()` 在本配置下可概括为：

```text
1. OuterSwitch operate（本配置对象数为 0）
2. 为各 AIC 产生或重试单播请求
3. AIC / RingConnection operate
   3.1 将上一拍 SRAM 的 packet 交付到 last_received
   3.2 receive FIFO → SRAM，最多 2 包
   3.3 四个目的 tap → shared receive FIFO
   3.4 source FIFO → ring，按 multi-tap 或 single-port-rr
4. InnerSwitch operate
   4.1 推进已有四级流水线到主 FIFO
   4.2 处理四个 ring 输入和已就绪主 FIFO 队首
5. 检查 last_received，记录完成与统计
6. DATA / REQ 各 ring 统一旋转一格
7. 记录 DATA 路径，timestep++
```

新请求可在同周期完成 source FIFO admission 和上环；新上环 packet 会参与当拍末尾
旋转。新进入 receive FIFO 的报文则不能在同拍搬入 SRAM，因为搬运步骤已经结束。
因此需要区分“产生、admission、上环、下环、交付”这些时刻。

## 9 固定深度存储汇总

以下为当前源码默认容量，范围是普通网络传输和 AIC 接收 staging。
写作时核对的 `build/CMakeCache.txt` 中，`NOC_INNER_SWITCH_FIFO_DEPTH=7`，其余
下表相关 FIFO override 为空，恰好与默认 `5+2` 的总深度一致。

| 存储位置 | DATA 实例数 | 单实例深度 | DATA 容量 | DATA+REQ 容量 |
|---|---:|---:|---:|---:|
| AIC per-tap source FIFO | 48×4 = 192 | 4 | 768 | 1,536 |
| AIC shared receive FIFO | 48 | 10 | 480 | 960 |
| AIC SRAM staging | 48 | 10 | 480 | 960 |
| InnerSwitch 方向主 FIFO | 48×4 = 192 | 7（5+2） | 1,344 | 2,688 |
| InnerSwitch 输入流水线 | 48×4 = 192 条 | 4 个单包级 | 768 | 1,536 |
| OuterSwitch U-turn FIFO | 0 | 无实例 | 0 | 0 |
| Ring slot | 764 | 1 | 764 | 1,528 |
| **合计固定 packet 存储位置** | — | — | **4,604** | **9,208** |

合计不包括逻辑 pending 请求、软件交付 vector、统计/trace 容器，以及特定 collective
才使用的计算和端点状态。当前 layout 没有 DRAM 节点。iTag 是 slot 预约元数据，
启用它也不会增加 packet 存储位置。容量合计表示实例化存储上限，不代表这些位置能在
某个 workload 下同时填满，也不代表网络吞吐。

容量来源为 [src/common.h](../../src/common.h)，可通过以下 CMake 项覆盖：

| 项目 | 对应含义 | 未覆盖时 |
|---|---|---:|
| `NOC_SEND_FIFO_DEPTH` | 每 tap source FIFO | 4 |
| `NOC_AIC_RECEIVE_FIFO_DEPTH` | AIC 共享 receive FIFO | 10 |
| `NOC_INNER_SWITCH_NORMAL_FIFO_DEPTH` | 主 FIFO normal admission 水位 | 5 |
| `NOC_INNER_SWITCH_EXTENDED_FIFO_DEPTH` | 默认总深度中的 extended 部分 | 2 |
| `NOC_INNER_SWITCH_FIFO_DEPTH` | 直接覆盖主 FIFO 物理总深度 | normal + extended |

若显式覆盖 total，实际物理深度以 total 为准，不能继续直接用 normal+extended 相加。
四级输入流水线独立于以上主 FIFO 深度配置，SRAM 深度仍为 10。

## 10 组件数量速查

| 组件 | DATA | REQ | 两平面合计 |
|---|---:|---:|---:|
| Reticle / Block | 同一个 Reticle、同一个 B00 | 共用 | 1 / 1 |
| AIC | 48 个共享设备 | 共用同一批 AIC | 48 个设备、96 个 RingConnection |
| H `Ring` | 6 | 6 | 12 |
| V `Ring` | 8 | 8 | 16 |
| InnerSwitch | 48 | 48 | 96 |
| InnerSwitch 输入流水线 | 192 | 192 | 384 |
| OuterSwitch | 0 | 0 | 0 |
| DRAM | 0 | 0 | 0 |

## 11 与图 1 对照阅读时容易混淆的地方

1. `1x1` 是一个完整 6×8 AIC Block。
2. H/V 正反 lane 属于同一个循环数组；H 有 50 slots，V 有 58 slots。
3. AIC、InnerSwitch 都是 48 个，但它们是不同对象；每个对象在每 channel 都有四个接点。
4. outer 类型 slot 不等于 OuterSwitch 对象；本配置没有跨 Block 仲裁或 U-turn FIFO。
5. `4B/4R` 不表示 buffer 深度；当前每个方向主 FIFO 是 7，source FIFO 是 4。
6. 四级流水线是额外真实存储，位置在 ring 输入与主 FIFO 之间，时延已体现在运行周期内。
7. `multi-tap` 每拍最多上环 4 包，不等于生成器每拍产生 4 包，也不等于接收端持续消费 4 包。
8. 图 1 是静态结构图，不能用线宽或排布推导某次实验的链路负载。
