# Bufferless Ring NoC：CHI 多环片上网络模型与 DV200 SoC 仿真平台

[English](README.md)

本仓库包含两部分：

1. **NoC 库**（`include/`、`src/`）：CHI 协议无缓存多环片上网络的 cycle-approximate ESL 模型，C++ 编写，以 SystemC 时间轴为基准。原本编译为 `libChiRingFabric.so`，作为 SoC 全系统性能模型中的互联（fabric）子模块。命名空间 `totem_v2_chi_ring`，IP 名 `ChiRingFabric`。
2. **围绕它的仿真平台**（`tests/`）：原 SoC 框架（CHI 端口、地址映射、调度器）不可用，平台按调用点重建库所需的接口并驱动它。`tests/soc_sim` 仿真 DV200 系统（12 颗 top die 堆叠在 2 颗 bottom die 上），`tests/esl_wrapper` 运行单环单元用例。

导入的库文件以哈希锁定（`provenance/esl-2026-09-15.json`）。`src/`、`include/` 中唯一的改动是实验性的 tag 策略和周期级 `*_ua` 模型：默认关闭，关闭时与原行为逐位一致，单独记录在第二份清单 `provenance/esl-2026-09-22-tagext.json` 中。

结果是这套重建 harness 的输出，不是经过校准的硅片数据。

## 目录结构

| 路径 | 内容 |
|---|---|
| `include/`、`src/` | NoC 库：19 个头文件（约 2.8k 行）、16 个源文件（约 9.5k 行），以及原始 `src/Makefile` |
| `lib/` | 原库构建的输出目录 |
| `tests/soc_sim/` | DV200 SoC harness：`soc.cpp` / `soc_main.cpp`（die、端点、时钟循环），`platform/`（CHI 端口、地址映射、端点、流量、Mux3dio、拥塞控制），`run_soc.py`（构建与运行），`gen_config.py`（按文档生成配置），`collapse_batch.py`（批量扫描），`makespan_report.py`（HTML 报告） |
| `tests/esl_wrapper/` | 单环单元 harness（用例 S0–S5）、缺失框架的兼容头文件、依赖下载脚本 |
| `docs/` | 硬件与 NoC 配置文档、真实 bottom die 拓扑与 DAW 映射、floorplan、平台介绍 PPT、FAQ 与研究文档（见[文档](#文档)） |
| `provenance/` | 导入文件与门控补丁的 SHA-256 清单 |
| `artifacts/`、`out/` | 构建产物与仿真结果（git 忽略，可重新生成） |

## 快速开始

环境：Python 3.9+、支持 C++17 的 `clang++`；报告需要 matplotlib（`pip install -r tests/soc_sim/requirements.txt`）。

```sh
# 1. 下载固定版本的公开依赖（Boost、spdlog、toml11），只需一次
python3 tests/esl_wrapper/bootstrap.py

# 2. 基线：12 top die + 2 bottom die，均匀读，关闭流控
python3 tests/soc_sim/run_soc.py --no-sanitize --stages C \
    --op read --top-dies 12 --cycles 600000 --output out/my_read
```

`run_soc.py` 会校验源文件哈希，构建 `soc_sim`（clang++、C++17，默认 `-O3`），用 `gen_config.py` 生成配置，运行仿真并写出 `out/my_read/report.html`。单次运行的输出在 `<output>/C/`：`summary.json`、`out/events.csv`、`out/group_summary.csv`（每核首次发出与最后完成时间，用于计算 makespan）、路由与性能 CSV。

阶段：`A` 只构建一颗 bottom die；`B` 为一颗 top die 加一颗 bottom die；`C` 为 N 颗 top die（`--top-dies 1..12`）加对应的 bottom die。

常用参数：

| 参数 | 含义 |
|---|---|
| `--op read\|write` | 均匀流量的读写类型 |
| `--traffic-pattern` | `uniform`、`broadcast`、`gather`、`reduce`、`allgather`、`allreduce`、`alltoall` |
| `--hotspot-frac 0.5 --hotspot-partition 0` | 一半请求打到 HA 分区 0 |
| `--open-loop --inject-prob p` | Bernoulli 开环注入，用于负载曲线 |
| `--flow-control on` | 按文档打开环上流控（top die Req 环） |
| `--cc-scheme` | 实验性拥塞控制：`srcfc`、`deficit`、`dbid`、`aimd`、`hat`、`ecn`、`tagwin` 等（默认 `none`） |
| `--itag-policy`、`--etag-fc` | 实验性 i-tag / e-tag 策略（门控的 `src/` 补丁） |
| `--die-threads N` | 单个长用例按 die 多线程，输出逐位一致 |

批量模式（可断点续跑，结果与 HTML 报告写入 `--output`）：`--batch-load-curve`、`--batch-pareto4`、`--batch-collective`、`--batch-collective-collapse`、`--batch-uarch`、`--batch-itag-scope`、`--batch-collapse-calib`。

直接调用 `soc_sim` 可执行文件时请使用绝对路径；相对路径的 `--config` 会在启动时崩溃。`run_soc.py` 已经处理了这一点。

### 可视化

NoC SimCity 把一次仿真回放成三维场景：环是跑道，交叉站是立柱，设备是建筑，flit 沿车道移动。不显式打开时不记录轨迹；打开后 `summary.json` 和 `events.csv` 与不记录时一致。

```sh
python3 viz/scripts/make_demos.py --only small_2top
cd viz && npm install && npm run dev
```

不带 `--only` 时还会生成 `uniform_read`、`uniform_write`、`hotspot`、`allreduce` 和 `flowctl_on`（12 颗 top die，记录 0–1500 ns 内的 flit）。单次运行等价于 `run_soc.py --viz --viz-window-ns 0:1500 --viz-txn-stride 32 --viz-name uniform_read`。页面读取 `viz/public/traces/<name>.json`。部署生产构建：`npx wrangler pages deploy viz/dist`。

布局不是估出来的：`tests/soc_sim/viz_layout.py` 读取两张拓扑图（`docs/bottom_die_topology/bottom_die_noc_topology.svg` 与 `docs/top_die_topology/top_die_noc_topology.svg`，以及各自的 `*_facts.json`）里的 `data-*` 属性，把每个 CS、环路径、设备、ConnectPoint 和 TSV 放到图上的位置；每颗 top die 通过它的 3DIO 链路对齐到所在的 bottom die。`viz_export.py` 会断言仿真拓扑与图一致，不一致就报错退出；`--bottom-svg` / `--top-svg` 可替换图的路径。改了布局或导出器之后，不必重跑仿真，直接重新打包已有录制：`python3 viz/scripts/make_demos.py --reexport`（加 `--only NAME` 只处理一个）。`python3 tests/soc_sim/viz_layout_check.py` 会打印各 die 的 CS 数、各 top die 的变换、TSV 偏差和环路径检查。

### 单环单元用例

```sh
python3 tests/esl_wrapper/run.py --jobs 4 --initialization explicit   # 默认开启 ASan/UBSan
python3 tests/esl_wrapper/run.py --jobs 4 --no-sanitize
```

一个 4-CS 环上的 7 个用例：空闲、双向单包、连续流量、扣留 credit 与恢复、双源竞争、流控开/关。每拍检查包身份、负载、容量与 credit 守恒。详见 [tests/esl_wrapper/README.md](tests/esl_wrapper/README.md) 与 [TEST_PLAN.md](tests/esl_wrapper/TEST_PLAN.md)。

当前状态：

| 模式 | 结果 |
|---|---|
| `--no-sanitize` | 7/7 通过 |
| 开 sanitizer，`--initialization explicit` | 6/7：S3（深背压）在 `TCsHighWay.cpp:535` 访问空 CHI flit |
| 开 sanitizer，默认 raw 初始化 | 4/7：S3、S4、S5_off 还会读到未初始化的 `m_injectFailByFc`（`TCsHighWay.cpp:666`） |

两处都是导入库自身的缺陷，有意保留暴露；不为通过测试而修改库。

## 文档

| 文档 | 内容 |
|---|---|
| [docs/soc_sim_platform.pptx](docs/soc_sim_platform.pptx) | 平台介绍（英文）：定位、拓扑、分层、术语、highway 微架构、仿真流程、读写一生、特性、benchmark、如何自己写 harness |
| [docs/noc_simulator_faq.html](docs/noc_simulator_faq.html) | FAQ（英文）：什么是 highway、静态/动态 leaf tag 与路由的关系、仿真如何运行 |
| [docs/uarch_top3.md](docs/uarch_top3.md) | Top3 控制方案的周期级微架构 |
| [docs/srcfc_ca_model/](docs/srcfc_ca_model/) | 源端流控 CA model 研究（PPT 与 PDF） |
| [docs/topology.md](docs/topology.md)、[docs/noc_setup.md](docs/noc_setup.md)、[docs/hardware_setup.md](docs/hardware_setup.md)、[docs/flowcontrol_setup.md](docs/flowcontrol_setup.md) | DV200 拓扑、NoC、硬件与流控配置；生成配置的依据 |
| [docs/bottom_manyring.csv](docs/bottom_manyring.csv)、[docs/bottom_daw.cfg](docs/bottom_daw.cfg)、`docs/port*.toml` | 真实 bottom die 拓扑、地址窗口 / 3DIO 映射与端口配置 |
| [docs/dv200-overall-floorplan.svg](docs/dv200-overall-floorplan.svg) | DV200 floorplan 概念图（示意） |

## 基线结果

12 top die、2 bottom die、512 B 请求、硬件 outstanding 上限（AIC 读 512、写 256）、关闭流控：

| 场景 | 结果 |
|---|---|
| 均匀读 makespan | 4403.2 ns，46080/46080 笔事务 |
| 均匀写 makespan | 4834.6 ns，46080/46080 笔事务 |
| 读负载曲线 | offered 5767 B/ns 时达到峰值 5761 B/ns，之后崩塌到 2.8–3.4 TB/s |
| 写负载曲线 | 平台约 5.5 TB/s，不崩塌 |

所有报告都可以用上面的批量模式在 `out/` 下重新生成。

## 适用范围与假设

- CHI 端口时序（一拍暂存可见）、harness 步进顺序、AIC/HA/Mux3dio 设备模型均按调用点重建；原框架不可用，无法对照。
- bottom die 链路延迟取文档区间中值；真实的每环参数文件不在仓库中。
- top die 3DIO 端口 0x50–0x57 在 harness 中强制为 3DIO 类型，因为库的 `devTypeByPort` 把 top die 上低于 0x80 的端口都归为 COC。
- `sllc_link_connect`（bottom 间 D2D）已解析但未建模。缓存一致性、HBM 时序与功耗不在范围内。

## 单独构建 NoC 库

```sh
cd src
make            # → ../lib/libChiRingFabric.so
make static     # → ../lib/libChiRingFabric.a
```

原始 `src/Makefile` 需要位于更大的 SoC 源码树中（`SOC_PATH := ../../../`），依赖 SystemC 2.3.1、Boost 1.60、spdlog、toml11 以及同级 IP（`chi_interface`、`Utility`、`PMU`、`ParSim` 等），无法独立编译。仿真平台改为直接编译 `src/*.cpp`，并使用 `tests/esl_wrapper/compat/` 与 `tests/soc_sim/platform/` 中的兼容头文件。

# NoC 库架构

## 核心特征

| 特征 | 说明 |
|---|---|
| **Bufferless ring** | 环上没有存放 flit 的队列。每个方向每拍只有一个槽位（`m_sendFlit`），过路 flit 占据该槽位，本地注入只能抢空槽 |
| **双向环** | 每个节点有 CC（逆时针 / 左）与 CW（顺时针 / 右）两条独立 highway |
| **通道独立** | Req / Rsp / Snp / Dat 四个 CHI 通道各自实例化一套完整的环，互不共享资源；每通道还可再拆 sub-channel |
| **多环互联** | 环之间通过成对的 RBRG（Ring Bridge）NI 直连，构成 H 环 / V 环网格 |
| **两阶段求值** | `work()` 做组合逻辑与仲裁决策，`xfer()` 做寄存器搬移，同拍内各节点的更新顺序无关 |
| **防饿死机制** | i-tag、e-tag、leaf-tag、change-ring 预留槽、U-turn、L1/L2 swap、环上流控 |
| **配置驱动** | 拓扑（CSV 风格）+ 端口策略（TOML），无需改代码即可换拓扑与仲裁策略 |

## 对象层次

```mermaid
graph TD
    MR["TMultiRing<br/><i>顶层：多环容器 + 全局路由表</i>"]

    MR --> RING["TRing × ringCnt<br/><i>一个物理环</i>"]
    MR --> MBR["m_manyBridgeList<br/>1×2 同 die bridge"]
    MR --> SBR["TSchedulerBridge<br/>1×2 跨 die bridge"]

    RING --> NET["TNetwork × channel × subChannel<br/><i>单通道环实例</i>"]
    RING --> BR1["m_bridgeList<br/>1×1 bridge"]

    NET --> RCFG["TRingConfig<br/>拓扑 / 链路延迟 / 预留槽"]
    NET --> CS["TCrossStation × nodeNum<br/><i>环上节点</i>"]

    RCFG --> CCFG["TCsConfig × nodeNum<br/>路由表 / 方向 / U-turn"]

    CS --> HW["TCsHighWay<br/><i>CC/CW 双向数据通路</i>"]
    CS --> NI["m_niList[UP, DOWN]<br/>最多 2 个本地 NI"]

    NI --> NID["TNetworkInterface<br/>设备侧"]
    NI --> NIR["TNetworkInterfaceRbrg<br/>跨环侧"]

    NID --> PCFG["TPortConfig<br/>缓冲 / 路由策略 / swap"]
    NIR --> PEER["m_rbrgNi ⇄ 对端环的 RBRG NI"]

    SBR --> BRX["TBridge"]
    MBR --> BRX
    BR1 --> BRX
    BRX --> NIM["NIs[niPort][channel][sub]<br/>→ TNetworkInterface"]
    NIM -.-> NID
```

**通道不是 flit 上的字段，而是独立的对象树。** `m_networkList[Req][0]` 与 `m_networkList[Dat][0]` 是两套完整、独立的 CrossStation + Highway + NI，只有 `TBridge` 把它们汇聚到同一个 CHI 设备端口上。

设备挂接项（`ConnectDev`）对 **1×1** 设备每个通道给出一个（环, CS, UP/DOWN）位置：设备挂在一个环上，一组 NI，由所在环 tick。对 **1×2** 设备每个通道给出两个位置：设备同时挂在两个环上，一个 bridge 后面两组 NI，按每个 flit 选中路由的起始环选择 NI。1×2 bridge 放在 `m_manyBridgeList`，跨 die 时放在 `m_schedulerBridgeList`，需要由调用方 tick。

## 单节点数据通路

```mermaid
graph LR
    LCS["左邻 CS<br/>highway"]
    RCS["右邻 CS<br/>highway"]

    subgraph HWB["TCsHighWay（本节点）"]
        BUFCC["m_highWayBuf[CC]<br/>延迟线 cap = inLat+1"]
        SLOTCC(("m_sendFlit[CC]<br/>唯一槽位"))
        SLOTCW(("m_sendFlit[CW]<br/>唯一槽位"))
        BUFCW["m_highWayBuf[CW]<br/>延迟线"]
    end

    NIU["NI — UP"]
    NIDN["NI — DOWN"]
    BRG["TBridge"]
    DEV["CHI 设备<br/>CPU / HA / SLLC / 3DIO ..."]

    LCS -->|storeFlit CC| BUFCC
    BUFCC -->|"getFlit: ready_time ≤ now"| SLOTCC
    SLOTCC -->|xfer_phase| RCS
    RCS -->|storeFlit CW| BUFCW
    BUFCW -->|getFlit| SLOTCW
    SLOTCW -->|xfer_phase| LCS

    SLOTCC -.->|"eject: tryWayToLocal"| NIU
    NIU -.->|"inject: tryLocalToWay"| SLOTCC
    SLOTCW -.->|eject| NIDN
    NIDN -.->|inject| SLOTCW

    NIU <--> BRG
    NIDN <--> BRG
    BRG <--> DEV
```

**链路延迟建模**：发送侧 `work_phase` 给 flit 打上 `ready_time = now + m_outLatency[dir]`，`xfer_phase` 把它 push 进邻居的 `m_highWayBuf[dir]`；接收侧 `getFlit()` 只在 `front()->ready_time <= now` 时才 pop。延迟完全由 `ready_time` 表达，circular_buffer 的容量 `inLatency+1` 只是在途窗口。入向延迟与出向交叉（`ccIn = cwOut`），对应同一根双向物理链路。

## 每拍执行相位

```mermaid
sequenceDiagram
    participant K as SoC 内核
    participant R as TRing
    participant N as TNetwork
    participant C as TCrossStation
    participant I as NI
    participant H as TCsHighWay
    participant B as TBridge

    Note over K: ===== work() 相：组合逻辑与仲裁 =====
    K->>R: work()
    R->>N: work()  (仅推进环时间)
    R->>C: work()
    C->>I: pre_work()  ← 消化上一拍 xfer 的缓冲/credit
    C->>H: work_phase()
    Note right of H: arbitration()<br/>getFlit / isTgtCs<br/>updateMergeInfo / setCandidate<br/>tryWayToLocal / tryItag / tryLocalToWay<br/>arbitrationFc / mark_lvl2_swap / updateLeafTagStatus<br/>打 ready_time
    C->>I: work()
    Note right of I: updateSwapState / updateInputCredit<br/>tryClearEtag / workFc / 统计
    R->>B: work()
    Note right of B: storeFlitFromOutside<br/>sendCredit / sendFlitOutFromNI

    Note over K: ===== xfer() 相：寄存器搬移 =====
    K->>R: xfer()
    R->>N: xfer()  (周期性 print_perf_log)
    R->>C: xfer()
    C->>H: xfer_phase()
    Note right of H: m_sendFlit → 邻居 m_highWayBuf
    C->>I: xfer()
    Note right of I: RBRG：跨环搬移到对端 NI<br/>设备 NI：xferFc
    R->>B: xfer()
    Note right of B: preXfer: pick_NI_to_insert<br/>pushFlitToIn / updateCredit<br/>getFlitFromNI<br/>xfer_phase: 采样设备 credit
```

`pre_work()` 存在的原因：`TCsHighWay::work_phase()` 的仲裁需要看到**上一拍 xfer 写入的**入向缓冲和 merge 计数。因此顺序固定为 `NI.pre_work → Highway.work_phase → NI.work`。

每个组件自带时钟：`while (ringTime < *m_pSocTime) { ringTime += period; 走一个 NoC 周期 }`。因此不同 NoC 频率的 die 可以共用一个驱动循环。DV200 harness 以 0.2 ns 为步长推进全局时间。

## flit 的一生

```mermaid
graph TD
    A["CHI 设备发出 Req/Rsp/Snp/Dat flit"] --> B["TBridge::storeFlitFromOutside<br/>new NetworkFlit(chiFlit)"]
    B --> C["initializeRoutingInfo<br/>查 m_routerMap[ch][src][tgt] → TRouter*<br/>跨 die 时 getPaPort 选出 die 出口"]
    C --> D["TBridge::preXfer → pick_NI_to_insert<br/>1×2 时按 dual-ring credit / RR / adapt 选 NI"]
    D --> E["TNetworkInterface::pushFlitToIn<br/>分配 flitID、定方向 outport_id<br/>算本环 m_tgtCs / m_tgtAllCs / m_tgtport"]
    E --> F["入向缓冲：share pool → split FIFO → inputHead"]
    F --> G{"Highway 槽位空？<br/>或可抢预留槽/i-tag/leaf-tag？"}
    G -->|否| H["注入失败<br/>累计 fail 计数 → 可能打 i-tag / 触发 swap / 发流控"]
    H --> G
    G -->|是| I["注入成功：占据 m_sendFlit[dir]"]
    I --> J["逐跳绕环<br/>每跳 ready_time += outLatency"]
    J --> K{"isTgtCs：<br/>本 CS 的位在 m_tgtCs 中？"}
    K -->|否| J
    K -->|是| L{"canSendFlitToLocal<br/>目标 NI 出向有槽？"}
    L -->|否| M["弹出失败<br/>打 e-tag 预约槽位 / 置 can_uturn<br/>继续绕环（looped_times++）"]
    M --> J
    L -->|是| N{"目标 NI 类型"}
    N -->|设备 NI| O["进入 m_outputBufList<br/>→ TBridge::getFlitFromNI<br/>→ sendFlitOutFromNI → CHI 设备"]
    N -->|RBRG NI| P["pushFlitToOut：routerLevel++<br/>重算下一环的 tgtCs / 方向"]
    P --> Q["RBRG::xfer：对端有 credit<br/>→ reInitializeNetworkFlit<br/>→ 对端 pushFlitToInBuffer"]
    Q --> F
```

**Credit**：设备的 TX credit 初值为 0。每个 NoC 周期，只要已发未用的 credit 少于 NI 空闲槽数（1×2 bridge 取两个 NI 的最小值），bridge 就为每个通道/sub-channel 再发一个 credit。设备几拍内即被补满；只有 NI 本身满了才会损失吞吐。

## 模块职责

| 类 | 行数(h+cpp) | 职责 |
|---|---|---|
| `TMultiRing` | 163 + 1756 | 顶层。读多环配置、建环、建 RBRG 对、Floyd 算环间距离、生成全局路由表、`connectDevice` 接入 CHI 设备、运行期目标 CS 掩码解析、组播/DMT 目标裁剪 |
| `TRing` | 58 + 102 | 一个物理环。持有 `[channel][sub]` 的 `TNetwork`，按序 tick 网络、节点、1×1 bridge |
| `TNetwork` | 73 + 377 | 单通道环实例。`constructRing()` 建节点并互连（HalfRing / FullRing），注入 change-ring 预留槽与静态 leaf-tag 槽，性能日志 |
| `TCrossStation` | 85 + 485 | 节点。编排 `pre_work → highway.work_phase → NI.work`，`calOutputDirection`，`createNi` / `createRbrgNi` / `initRbrgSlot`，性能计数快照 |
| `TCsHighWay` | 180 + 1470 | **环上数据通路**。双向槽位仲裁、eject / inject、i-tag / leaf-tag / 预留槽 / U-turn / L2 swap 标记、流控包转发、忙闲与失败统计 |
| `TNetworkInterfaceBase` | 367 + 1256 | NI 基类。三级入向缓冲 + credit、出向 merge、e-tag、L1/L2 swap 状态机、令牌桶流控、cbusy、统计 |
| `TNetworkInterface` | 69 + 785 | 设备侧 NI。**方向选择与所有路由策略**（最短路 / adaptive / ratio-WRR / HA / SLLC / UB 动态 / busy-direction / highway redirect）、DAT 组播拆分、DMT 目标优化 |
| `TNetworkInterfaceRbrg` | 59 + 386 | 跨环 NI。与另一环上的对端 NI 成对；`pushFlitToIn` 被禁用（只能从 highway 弹出进入）；`reInitializeNetworkFlit` 重置环内状态；索引池式 merge 输出 |
| `TNetworkInterfaceXbar` | 185 + 910 | SLLC 侧 CHI pipe / crossbar。PIPE 1:1 直通；CROSSBAR 私有+共享缓冲 + 目标仲裁；inter-SLLC 低功耗 Tx/Rx 门控与排空检测 |
| `TBridge` | 105 + 747 | CHI 设备适配器。CHI flit ⇄ NetworkFlit、路由信息初始化、NI 选择、credit 协议、设备/环频率比（`m_freqDivision`） |
| `TSchedulerBridge` | 41 + 54 | 为不归属任何单一 `TRing` 的 1×2 / 跨 die bridge 提供统一 tick（`m_token` 未使用） |
| `TReserveState` | 50 + 122 | e-tag 状态机：tag / check / grant / clear |
| `TRingConfig` | 120 + 489 | 环级配置解析 + `generateCsConfig()`（Floyd 算环内最短路、生成每 CS 路由表与绕环周期） |
| `TCsConfig` | 83 + 103 | 每 CS 的派生配置（路由表、链路延迟、绕环方向、U-turn），不读文件 |
| `TPortConfig` | 177 + 309 | 每端口 TOML：`[common]` 打底，`[req]/[rsp]/[snp]/[dat]` 覆盖 |

行数为导入的原始文件。

## 关键机制

### 无缓存环的注入/弹出仲裁

`TCsHighWay::arbitration()` 不是统一的 RR 仲裁器，而是**结构化优先级**：

1. **U-turn 节点**（`m_isUturn`）：只执行 `tryUTurn()` 并立即返回，不弹出、不注入、不打 tag。
2. **`m_canInsertAfterRemove || m_directConnect`**：先 eject 后 inject。成功弹出会把 `m_sendFlit` 置空，本地注入同拍即可填补。
3. **默认**：先 inject 后 eject。注入看到的是环上原有占用者；即使随后弹出腾空，本拍也不再利用。

本地两个端口（UP / DOWN）用 `m_localInputTokenList[dir]` 做 RR：上次的赢家最后尝试。

**"环上流量恒胜"**：当 `m_sendFlit[dir]` 持有 `valid` flit 时，本地注入无法覆盖它。能进入非空槽位的三种情况，占用者都必须是 `valid == false` 的占位 flit：

| 途径 | 条件 |
|---|---|
| L1 swap 抢占 | NI 处于 `m_l1SwapState`，占用者无效 |
| `tryRbrgSlotProcess` | 占用者是未被使用的 change-ring 预留槽，且 `canUseResvervedSlot` 匹配设备类型/zone/CSID/RingID |
| `tryLeafTagProcess` | 占用者是无效的动态 leaf-tag 槽，且注入方设备类型为 COC |

### 防饿死机制对比

| 机制 | 保护对象 | 原理 | 状态载体 |
|---|---|---|---|
| **i-tag** | 注入饿死 | 注入连续失败达 `itagThreshold × 2` 拍后，在**过路 flit** 上打 `sender_tagged`。该 flit 绕环一周弹出后变成无效占位，回到本 CS 时 `tryItagProcess` 让等待者顶上 | `NetworkFlit` 标志位 + 每 highway 一个 `m_haveItag` |
| **e-tag** | 弹出饿死 | 目标 NI 出向满时，环上 flit 用 `tryToTag` 预约一个出向槽位；NI 在 `popFlitFromOut` 时 `grantReserveSlot`，在预计绕环回归前 `m_etagReserveCycle` 拍把槽位锁住 | 每 NI 一个 `TReserveState` |
| **静态 leaf-tag** | 特定设备注入 | 建环时在指定 CS 预置无效占位 flit，只有 COC（AI top die）/ SLLC_D2U（IO die）能消费 | `is_sta_leaf_tagged` + `changeRingCanUseFlagList` |
| **动态 leaf-tag** | 注入饿死（自适应） | 开启动态 tag 的环上**每个 CS** 滑窗统计自身注入失败率，按 `m_dyn_leaf_tag_th[]` 带迟滞升降等级，等级决定给多少过路槽位打 tag；只有 COC 能注入被打 tag 的空槽 | `m_input_fail_cycle_list` + 等级机 |
| **change-ring 预留槽** | 跨环 / 特权设备注入 | 建环时预置无效占位 flit，限定可用设备类型（RBRG / CPU / 3DIO）、目的 zone、CSID 或目标 RingID | `changeRingReserved*` 字段族 |
| **U-turn** | 弹出失败后的滞留 | U-turn 节点在两个方向都允许掉头时交换 CC/CW 槽位内容，最多 3 次 | `can_uturn` / `uturn_times` |
| **L1 swap** | 注入饿死 / 出向背压 | NI 强制只走某一方向，"一进一出"：只有该方向有本地目的 flit 时才允许注入；允许注入错误方向绕远路 | `m_l1SwapState` |
| **L2 swap** | 长期拥塞 | 给在途 flit 打 `m_secSwapFlag`，并 OR 入通往 swap main ring 的额外目标 CS，让流量改道其他环疏散 | `m_l2SwapState` + `mark_lvl2_swap` |
| **环上流控** | 全局拥塞 | NI 把注入失败率映射成 `m_fcValue` 等级，封装进 `NetworkFlowCtrl` 沿环广播（`m_fcSpreadCnt` 为跳数预算）；收到方用令牌桶限制注入速率 | `m_flowCtrlTable` + `m_tokenBucketFc` |

leaf-tag、i-tag、e-tag 只决定 NI 可以使用哪个空槽，从不改变 flit 的路径；但槽位损失仍会影响性能。

### NI 入向缓冲三级结构

```mermaid
graph LR
    DEV["TBridge<br/>pushFlitToIn"] --> SH["share buffer<br/><i>共享池</i><br/>m_shareBuffer[]<br/>+ 空闲索引表<br/>+ 每方向已用索引队列"]
    SH --> SP["split buffer<br/><i>方向私有 FIFO</i><br/>m_splitBuffer[CC/CW]"]
    SP --> HD["input head<br/><i>1 拍注入寄存器</i><br/>m_inputHead[CC/CW]"]
    HD --> ARB["candidateArb<br/>→ peek/popCandidate"]
    ARB --> HWY["TCsHighWay"]
```

四种形态由 `m_shareBufferEn` / `m_singleSplitEn` / `m_doubleSplitEn` 组合决定（单/双 split 互斥）：share-only 走 share→head；double-split+share 走全三级；head-only 直接进 head。同一个 share 槽位的索引可以同时挂在 CC 和 CW 两个已用队列上（`m_broadcastSplitEn`），一份存储、两个逻辑方向。DV200 基线中设备与 3DIO 端口为 share-only，change-ring 端口为 head-only。

Credit 归还有延迟（`m_crdReadyTime`，默认 2 拍），用 `m_crdRdyTimeForShare/Split` 建模。`TBridge` 对外通告的 credit 是所有挂接 NI 的**最小值**。

`candidateArb` 的方向选择优先级：单侧有效（可被 `m_inputHighwayRedirectEn` 改道）> i-tag 命中 > L1 swap 强制 > 空闲 highway > 占用率高者（`m_busyDirectionEn` 加偏置）> 上次方向取反。

### 出向 merge

两条 highway 弹向同一个 NI 输出 FIFO。`updateMerge()` 用**上一拍**的进出计数派生 `m_isOutFull` 和 `m_mergeRR`，`noReservedBuf(dir) = m_isOutFull || (m_mergeRR && dir != m_rrMergeDirection)`，保证两个方向不会在同一拍抢占最后几个槽位。`noReservedBuf` 为真时，环上 flit 只能走 e-tag 路径。

## 路由体系

### 三层地址

```mermaid
graph TD
    P["CHI portId<br/><i>catDiePortId(die, 端口号)</i>"] --> R["TRouter<br/>m_routerPath[路径][跳] = TRouterNode(ring, cs, port, direction)<br/>m_priDist / m_secDist / m_selectId / m_vringDetourIdx"]
    R --> M["uint64_t CS 位掩码<br/>m_tgtCs      本环优选弹出 CS<br/>m_tgtAllCs   本环全部可接受 CS<br/>m_tgtport    该 CS 用 UP(0) 还是 DOWN(1)"]
    M --> D["每 CS 路由表<br/>TCsConfig::m_routeTableMap[tgtCs] → 出端口"]
```

`m_tgtCs` 等是 `uint64_t` 按 CS id 的位掩码，因此 **`CS_NUM ≤ 64`（代码中有断言）**。`isTgtCs()` 命中优选 CS 后执行 `m_tgtCs = m_tgtAllCs`，把所有等价目标解锁为合法弹出点。

### "跳" = 换环次数

| 类型 | 场景 | 路径节点序列 |
|---|---|---|
| **0-hop** | 同环 | `[src, tgt]` |
| **1-hop** | H 环 ↔ V 环，过一个 RBRG | `[src, conSrc, conDst, tgt]` |
| **2-hop** | V → H → V | `[src, V-RBRG, H入, H出, V-RBRG, tgt]`，限定设备类型对（HA / D2D / D2U / 3DIO / STARS / SDMAM） |
| **V 环绕行** | 相邻 V 环组，避开瓶颈 | 6 节点绕行路径，记录在 `m_vringDetourIdx` |

`m_routingStrategy1Hop`（0–4）决定 1-hop 选路以源环、目的环、总和、H 跳还是 V 跳为主排序键；`m_routingStrategy2Hop`（0–1）同理。`SpecialRoute` / `SpecialPRBSRoute` 可直接覆盖 `m_routerMap` 中的任意条目。`mrgSameGrpRte()` 把 `portIdGroup` 中等价端口的路径求并集，实现"任选其一"。

环间距离用 `common.h` 的 `MultiFloyedShortestPath`（保留所有等价首跳），边权：同环 1、每个 `ConnectPoint` 2。

### 路由决策点

| 时机 | 代码 | 决策 |
|---|---|---|
| 建环 | `TMultiRing::createRouter`、`generate0/1/2HopRouter` | 每通道、每对（源端口, 目的端口）的候选路径 |
| flit 进入 NoC | `TBridge::initializeRoutingInfo` | 跨 die 目标 → 本 die 出口端口（`getPaPort`），选定路径 |
| flit 进入某个环 | `TNetworkInterface::pushFlitToIn`、`TNetworkInterfaceRbrg::pushFlitToOut` | 本环的 CC/CW 方向与目标 CS 掩码 |
| 每个 CS | `TCsHighWay::isTgtCs` | 只判断"是否在此弹出"；highway 从不选路 |

### NI 侧的路由策略

优先级（非 adaptive 分支）：**ratio-WRR > HA 特殊路由 > SLLC 特殊路由 > UB 动态路由 > 最短路**。

| 策略 | 触发 | 行为 |
|---|---|---|
| ratio routing | TOML `[[channel.ratioRouting]]` 匹配 src/tgt | 2 路 WRR 在"最短方向"与"反方向"之间按权重分流 |
| HA 特殊路由 | `m_ha_special_routing` 且目的是 SLLC | 硬编码 1:2 RR（最短:反向） |
| SLLC 特殊路由 | `m_sllc_special_routing` 且目的 HA 在硬编码 ID 列表中 | 同样 1:2 RR |
| UB 动态路由 | 滑窗注入失败数 > `m_ubDynRoutingFailTh` | 强制反向，卸载拥塞方向 |
| adaptive | `m_adaptRouteFlag` | 重算本环目标；double-split 入队时按占用率差 / credit 决定改换缓冲方向 |
| dual-ring（在 `TBridge`） | 设备挂两个 NI | 优选 NI credit ≤ `LowCrd` 且另一侧 ≥ `HighCrd` 时改道；相等时 RR |
| DMT 目标交换 | SLLC_D2D 上的 DAT DMT 广播 | 比较两个目标距离，把近的换到前面先弹出 |

## 配置体系

三套独立的解析器，三种格式：

| 层级 | 格式 | 解析入口 | 主要内容 |
|---|---|---|---|
| 多环 fabric | 自定义行式 token | `TMultiRing::readConfigFile` | `ring_cnt` / `Hring_cnt` / `sub_channel_cnt` / `ConnectPoint`（环间 RBRG）/ `ConnectDev`（设备接入）/ `SpecialRoute` / `routingStrategy*Hop` / `portIdGroup` / `swapMainRing` / DMT 优化开关 |
| 单环拓扑 | CSV 风格 | `TRingConfig::readConfigFile`，3 层叠加 | `CS_NUM` / `Node_list` / `Topology`（HalfRing \| FullRing）/ `Link` / `Special_Routing` / `UturnConnect` / change-ring 预留槽族 / leaf-tag / 流控 |
| 单端口策略 | **TOML** | `TPortConfig::parseToml` | 缓冲深度与使能、延迟、credit、i-tag 阈值、adaptive / dual-ring / busy-direction / UB 动态路由、L1/L2 swap 阈值、cbusy、`[[wrrD2uWeight]]`、`[[ratioRouting]]` |

环配置读取顺序为 `Network_parameter_common.csv` → `Network_parameter{ringId}.csv` → `Network_parameter{ringId}.csv_{Req|Rsp|Snp|Dat}`，后者覆盖前者；端口 TOML 以 `[common]` 打底、按通道覆盖。`TCsConfig` 不读文件，由 `TRingConfig::generateCsConfig()` 派生。

运行期从 `TSocCfg::m_cfgPath` 下的 `ring_cfg/` 读取。DV200 的配置由 `tests/soc_sim/gen_config.py` 按配置文档生成，真实 bottom die 文件从 `docs/` 复制。

## 可观测性

- **性能日志**（spdlog logger `RingPerf`）：`TNetwork::xfer()` 每 `get_interval("RingPerf") × nocFrequency` 拍调用 `print_perf_log()`，逐 CS 输出区间值与累计值 CSV：highway 有效占用率（`cc_out_valid` / `cw_out_valid`）、弹出失败后的绕环次数（`*_loop_cnt`）、注入/弹出失败计数、NI 进出计数、L1/L2 swap 占用拍数、缓冲最大占用、平均时延。
- **调试日志**（`m_debugLogger`）：`RING_DEBUG` 宏控制，逐 flit 打印路由、tag、swap、流控决策。
- **cbusy 回压**：`m_ejectCbusyEn`（弹出失败滑窗）与 `m_bufCbusyEn`（输出缓冲占用分档）把 0–3 的 cbusy 值写回 CHI DAT/RSP flit。

## 已知的未完成项与死代码

| 位置 | 情况 |
|---|---|
| `TCsHighWay::tryDirectToNi` | 只有声明；direct-connect 实际内联在 `tryLocalToWay` 中 |
| `TCsHighWay::canUTurn` | 基于距离的掉头判断位于 `return true` 之后，永不执行 |
| `TNetworkInterfaceBase` 流控 punish 阶梯 | `m_flowCtrlPunish` / `m_flowCtrlCreditRateEnterPunish` 从未被写入，递进惩罚算法被注释。当前策略是二值的：拥塞→固定 `rateBase`，否则 1.0 |
| `m_l1SwapExitByInBuffer` / `m_l1SwapInBufferTh` | 配置被解析，但 L1 swap 退出条件 3 硬编码为 `true` |
| `m_inputheadBypass` | 被解析与校验，数据通路中从未使用 |
| `TNetworkInterface::m_prbs11` | 声明后从未引用；ratio routing 的随机性来自 `std::hash` 播种的 `TWrrArbitor` |
| `TSchedulerBridge::m_token` | `resize` 后从未读写 |
| `TMultiRing::getGoSwapAllRingCs` / `m_sllcOnePortBridgeList` | 有定义/声明，无调用者/无填充者 |
| `TReserveState::grantReserveSlot` | 剩余时间 `reservCycle` 为 `uint32_t`，绕环超时后会下溢 |
| `TNetworkInterfaceXbar` PIPE 模式 | 深度 12、延迟 1 为硬编码 |
| `include/power_monitor.h` | 空文件 |
| 2-hop / V 环绕行 | H 环编号（8/9/11/10）、HA 分组、SLLC ID 列表等为产品特定硬编码 |
| `TMultiRing::getNisByPortId` | 只扫描 `m_bridgeList`（1×1），看不到 `m_manyBridgeList` 与 scheduler bridge |
| `TNetworkInterfaceBase::m_injectFailByFc` | 构造函数未初始化（UBSan 报在 `TCsHighWay.cpp:666`）；harness 显式赋值 |
| `TCsHighWay.cpp:535`（弹出路径） | 深背压下经空 CHI flit 访问成员（UBSan，esl 用例 S3） |

## 术语表

| 术语 | 含义 |
|---|---|
| CS | Cross Station，环上节点（router） |
| Highway | 节点内的环向数据通路，CC（逆时针/左）与 CW（顺时针/右） |
| NI | Network Interface，节点本地端口，位于 UP / DOWN 两个位置 |
| RBRG | Ring Bridge，连接两个环的一对跨环 NI（不是 CHI 设备，没有 TBridge） |
| flit | 环上传输单元，`NetworkFlit` 包裹一个 CHI Req/Rsp/Snp/Dat |
| i-tag / e-tag | 注入侧 / 弹出侧的槽位预约标记 |
| leaf-tag | 为某一类设备（AI top die 上为 COC）预留的槽位；静态（固定 CS）或动态（任意 CS，按失败率） |
| swap | 拥塞偏转：L1 强制单方向，L2 改道到 swap main ring |
| H 环 / V 环 | 水平环（id < `Hring_cnt`）/ 垂直环 |
| DMT | Direct Memory Transfer，一个 DAT flit 携带两个目标 |
| AIC | top die 上的 AI core |
| COC | top die 上的 Coalesce buffer（`topology.md`）；`noc_setup.md` 称其为计算簇 |
| HA | bottom die 上位于 HBM 前的 home agent |
| 3DIO / Mux3dio | top 与 bottom die 之间的垂直端口 / harness 中该链路的模型 |
| SLLC D2D / D2U | 系统级缓存端口：die 到 die / die 到上层 |
| DAW | Die address window：把地址映射到 HA 分区以及通往它的 3DIO 端口 |
| cbusy | NoC 回写给设备的 CHI 拥塞反馈值（0–3） |
