# 从物理第一性原理到跨层协同：3D NoC 的拓扑演进、路由流控与稀缺资源调度深度洞察

> **摘要**：随着摩尔定律向三维异构集成（TSV 堆叠、Cu-Cu 混合键合与单片 3D）演进，片上网络（Network-on-Chip, NoC）正经历从“二维平面均匀互连”向“三维非对称受限互连”的范式转移。早期研究往往将 3D NoC 理想化为 Z 轴对称扩展的 3D-Mesh，认为其天然具备更短的直径与更高的双剖面带宽（Bisection Bandwidth）。然而，工业界与体系结构前沿实践表明，**垂直互连节距（Pitch）与净空区（KOZ）开销、三维热通量叠加、跨层异构时钟/电压域失配以及垂直通道脆弱性**四大物理约束，从根本上重塑了 3D NoC 的设计空间。本文从底层物理第一性原理出发，系统解构 3D 拓扑（对称/稀疏 3D-Mesh、3D 无缓冲环与偏转网络、混合动态总线及单片 3D 拆分拓扑）的帕累托边界，深入剖析非对称三维空间下的死锁规避路由、位宽失配流控以及稀缺资源调度机制，并探讨面向 AI 算力堆叠与 3D Chiplet 的下一代微架构演进方向。

## 一、 物理第一性原理：打破“对称三维扩展”迷思的四大物理约束

在二维平面（2D IC）中，X 轴与 Y 轴共享相同的金属布线层制造工艺、相近的单位长度RC延迟以及均匀的散热边界条件（均紧贴散热器或衬底）。因此，2D NoC 的微架构设计长期建立在**空间同质性（Spatial Homogeneity）**假设之上。然而，当芯片在垂直维度（Z 轴）堆叠时，物理定律在水平与垂直方向上呈现出极端的非对称性，直接决定了上层拓扑、路由与流控的成败。

### 1. 垂直互连的几何与电气非对称性：低延迟与窄带宽的结构性悖论

在 3D 集成电路中，层间垂直互连技术经历了从微凸点（Micro-bump）与硅通孔（Through-Silicon Via, TSV），到高密度铜-铜混合键合（Cu-Cu Hybrid Bonding），再到单片三维层间通孔（Monolithic 3D Inter-Tier Via, M3D ITV）的代际演进。尽管不同工艺的几何尺度跨度极大，但在当前主流的 TSV 与 3D Die-to-Die 堆叠中，水平互连与垂直互连存在显著的**带宽密度倒挂**：

* **极短的物理距离与飞行时间优势**：单层减薄硅片（Thinned Die）的厚度通常仅为 $10\sim 50\ \mu\text{m}$，而水平方向上单个计算核或 Tile 的边长在 $1\sim 3\ \text{mm}$ 量级。这意味着 Z 轴跨越一层的物理距离比水平跨越一个 Tile 短 $20\sim 100$ 倍。在电气特性上，垂直信号无需经过长距离中继器（Repeater）流水线即可在单周期内跨越一层甚至多层（Multi-tier Single-Cycle Traversal）。
* **严苛的节距（Pitch）与净空区（KOZ）面积税**：传统 TSV 的直径在 $2\sim 10\ \mu\text{m}$ 之间，节距（Pitch）通常为 $4\sim 20\ \mu\text{m}$，且由于铜与硅衬底的热膨胀系数（CTE）失配会在 TSV 周围产生机械应力场，改变载流子迁移率，必须在每个 TSV 周围留出无法布置晶体管的净空区（Keep-Out Zone, KOZ）。若在每个路由器节点部署双向 128-bit 全位宽垂直通道（加上控制信号、时钟与冗余修复引脚，约需 300+ 根 TSV），其 TSV 阵列与 KOZ 面积将直接吞噬局部逻辑面积的 $5\%\sim 15\%$，并严重阻塞层内全局金属布线通道。
* **寄生电容与驱动功耗开销**：单根微米级 TSV 的寄生电容高达 $10\sim 50\ \text{fF}$，远高于同长度的片内中间层金属线（约 $0.2\ \text{fF}/\mu\text{m}$）。因此，3D NoC 面临的核心物理约束是：**Z 轴具备极低的传播延迟潜力，但垂直引脚资源极度稀缺且单位引脚面积代价高昂**。这一非对称性迫使架构师放弃“处处全连接、处处等位宽”的理想化假设。

| 互连维度与工艺形态 | 典型节距 (Pitch) | 单通道物理长度 | 寄生电容 (典型值) | 面积/布线侵入性 (KOZ) | 对 3D NoC 架构的核心约束 |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **层内水平金属互连 (2D Intra-Tier)** | $0.03\sim 0.1\ \mu\text{m}$ | $1000\sim 3000\ \mu\text{m}$ | $150\sim 400\ \text{fF/mm}$ | 无硅面积开销（占用金属层） | 延迟受限于 RC 常数与中继器级数，但水平布线带宽充裕 |
| **传统硅通孔 (TSV-based 3D)** | $5\sim 20\ \mu\text{m}$ | $20\sim 50\ \mu\text{m}$ | $15\sim 50\ \text{fF/via}$ | 高（存在机械应力 KOZ，穿透有源层） | 垂直引脚高度稀缺，驱动支持稀疏拓扑、串行化与动态垂直总线 |
| **Cu-Cu 混合键合 (Face-to-Face / Back)** | $1\sim 5\ \mu\text{m}$ | $1\sim 10\ \mu\text{m}$ (界面) | $1\sim 5\ \text{fF/pad}$ | 中低（F2B 仍需背面 TSV 配合） | 显著缓解接口密度瓶颈，但多层堆叠（>2层）仍受限于穿透 TSV |
| **单片 3D 层间通孔 (Monolithic 3D ITV)** | $0.05\sim 0.2\ \mu\text{m}$ | $0.1\sim 0.5\ \mu\text{m}$ | $< 0.5\ \text{fF/via}$ | 极低（等同于局部通孔 Via） | 彻底解除垂直密度限制，允许路由器内部逻辑（缓冲/交叉开关）跨层拆分 |

### 2. 三维热通量叠加与垂直热耦合墙（Thermal Coupling Wall）

在 3D 堆叠结构中，只有最顶层（或最底层）直接接触主散热器（Heat Sink）。设 $N$ 层芯片堆叠，第 $k$ 层到散热器的等效热阻为 $\sum_{i=1}^{k} R_{\text{th}, i}$，则稳态下远离散热器的内部层温升 $\Delta T_k$ 满足一维热传导近似关系：

$$\Delta T_k = \sum_{i=1}^{k} R_{\text{th}, i} \cdot \left( \sum_{j=i}^{N} P_j \right)$$

这一物理公式揭示了 3D NoC 的两个致命热学特征：
1. **功率密度的超线性热累积**：远离散热器的层级不仅散热路径最长（热阻累加），而且其散热通路与上层芯片的发热源重叠。NoC 路由器作为高频翻转模块（尤其是缓冲器写操作与 Crossbar 多路复用），在满载下占芯片总功耗的 $15\%\sim 30\%$。
2. **垂直热柱效应（Thermal Pillar Effect）**：在三维空间中，如果流量向网络几何中心聚集（如中心节点的 XYZ 路由交叉点或高频使用的垂直 Elevator 通道），垂直对齐的多个路由器会同时高负载运转，形成贯穿多层硅片的“垂直热柱”。局部高温不仅导致漏电功耗（Subthreshold Leakage）呈指数级上升并引发正反馈热失控（Thermal Runaway），还会加剧 TSV 界面处的电迁移（Electromigration）失效，并使跨层链路出现温度诱导的传播延迟漂移（Thermal-Induced Delay Variation）。

### 3. 跨层异构工艺、时钟偏斜与电源完整性（PDN & Clocking Asymmetry）

现代 3D 架构 increasingly 走向**异构堆叠（Heterogeneous 3D Integration）**——例如顶层采用 3nm 高性能工艺构建乱序执行核，中间层采用 5nm/7nm 高密度 SRAM 工艺构建 L3 Cache（如 AMD 3D V-Cache 范式扩展），底层采用成熟工艺构建 I/O 与电源管理。这种异构性带来三大电气挑战：
* **跨层时钟分布网络（3D CDN）偏斜**：不同层级的晶体管转换速率、温度梯度与供电电压波动不同，维持全芯片跨层同步时钟需要极高功耗的跨层锁相环（PLL/DLL）或对称 3D H-Tree，工程上往往被迫采用**全局异步局部同步（GALS）**或**准同步（Mesochronous）**跨层接口。
* **供电网络（PDN）压降与同時开关噪声（SSO）**：电源电流同样需要通过垂直 TSV 输送至各层。当高带宽垂直数据通道同时翻转时，信号 TSV 与供电 TSV 之间的电感耦合会引发严重的 SSO 与局部 IR-Drop，限制了单个垂直束在同一时钟沿允许同时翻转的最大位宽。

### 4. 垂直通道脆弱性与良率耦合（Defect Vulnerability & Yield Coupling）

片内水平金属互连的失效率极低，而垂直 TSV 及键合界面在制造过程中容易出现空洞（Voiding）、对准偏移（Misalignment）、氧化层针孔（Pinhole）导致的漏电以及热循环微裂纹。若 3D NoC 拓扑与路由算法假设所有节点均具备完好的垂直通道，一旦单根或单束 TSV 失效，缺乏容错重路由能力的协议将导致整颗 3D 堆叠芯片报废。因此，**物理层的不完美性强制要求拓扑与路由具备对非均匀、残缺垂直连通图（Irregular Vertical Connectivity）的原生适应能力**。

---

## 二、 3D 拓扑空间演进：在面积、延迟、带宽与热耗散之间重绘帕累托边界

面对上述四大物理约束，简单将 2D 拓扑在 Z 轴复制并全连接的设计思路已被证明在面积效率与热学上不可持续。当前学术界与工业界围绕 **全连接对称 3D-Mesh、部分连接/混合总线 3D-Mesh、3D 无缓冲环与偏转拓扑（3D Bufferless Ring / Deflection）、以及单片 3D 细粒度拓扑** 展开了激烈博弈。

### 1. 对称全连接 3D-Mesh vs. 柱状稀疏/动态总线混合拓扑（Sparse-Pillar / dTDMA Bus-Mesh Hybrid）

* **对称全连接 3D-Mesh（Symmetric 3D-Mesh）**：
  * **微架构特征**：每个层内维持 2D-Mesh 连接，每个节点均配备向上（Up）与向下（Down）双向垂直链路。路由器端口数（Radix）从 2D 的 5 端口（N, S, E, W, Local）增加至 **7 端口（N, S, E, W, Up, Down, Local）**。
  * **核心优势**：拓扑高度规整，网络直径从 $\mathcal{O}(N^{1/2})$ 降至 $\mathcal{O}(N^{1/3})$，双剖面带宽在垂直方向充裕，维序路由（XYZ DOR）无需额外虚拟通道即可天然无死锁。
  * **物理劣势（致命伤）**：其一，路由器内部交叉开关（Crossbar）与虚通道分配器（VC Allocator / Switch Allocator）的硬件复杂度随端口数呈二次方增长（$5\times 5 = 25$ 交叉点增至 $7\times 7 = 49$ 交叉点，面積与功耗几近翻倍，且仲裁关键路径拉长，拖累主频）；其二，每个 Tile 强制打穿全位宽 TSV 束造成巨额 KOZ 面积损失；其三，由于 Z 轴层数通常很小（$Z \in [2, 8]$，远小于 X/Y 维度的 $8\sim 64$），垂直短距离无需逐跳（Hop-by-Hop）寄存，在每一层都进行“入缓冲—路由计算—VC分配—开关分配—跨层传输”反而将わずか数十皮秒的物理飞行时间人为膨胀为 $N_z \times 3\sim 4$ 个时钟周期的路由器流水线延迟。

* **非对称混合拓扑：2D-Mesh + 垂直动态时分复用总线（2D-Mesh with Vertical dTDMA Pillars）与部分连接 3D-NoC**：
  * **微架构特征**：顺应“Z 轴层数少、物理距离极短（单周期可贯穿全栈 $2\sim 4$ 层）、但垂直面积贵”的物理定律，将垂直链路从“逐跳点对点连接”改造为**贯穿多层的共享垂直快速通道（Dynamic Time-Division Multiplexed Vertical Bus / Pillar）**，并且仅在部分网格节点（Sparse Vertical Pillars）部署垂直通道。
  * **核心优势**：跨任意多层（如 Layer 0 直达 Layer 3）仅需 **1 次垂直总线仲裁 + 1 个周期物理传输**，彻底消除了中间层路由器的转发流水线延迟与动态缓冲功耗；路由器端口数回落至 **6 端口**（单一垂直双向端口接入共享柱）或在非柱节点保持 **5 端口**，大幅削减 KOZ 与 Crossbar 面积。
  * **核心劣势**：垂直总线在同一时刻仅允许一个层级的发送器驱动（尽管支持单周期向多层广播/多播），高并发跨层流量下垂直仲裁器（Centralized/Distributed Pillar Arbiter）易成为争用瓶颈，且非均匀垂直柱分布打破了拓扑对称性，显著增加了无死锁路由的设计复杂度。

### 2. 3D 无缓冲拓扑：3D Bufferless Ring 与 3D 偏转网络（3D Deflection Mesh）

在 3D 堆叠芯片（尤其是高核数加速器与近存计算架构）中，传统虚通道输入缓冲（Input VC Buffers，通常基于 SRAM 或高密度寄存器文件）占据了 NoC 总面积的 $50\%\sim 65\%$ 以及静态漏电功耗的 $60\%$ 以上。在散热受限的 3D 内部层，消除输入缓冲具有极大的工程诱惑力。由此催生了两条无缓冲（Bufferless）演进路线：

#### (a) 3D 偏转网格（3D Deflection Mesh，如 3D-BLESS / 3D-CHIPPER 衍生架构）
* **工作机理**：彻底移除输入 FIFO 缓冲，仅保留流水线锁存器（Pipeline Registers）。只要输入端口到达的微片（Flit）数量不超过路由器输出端口总数（Radix = 7），路由器总能为每个输入 Flit 分配一个输出端口。当两个 Flit 同时竞争同一个最优输出端口（Productive Port）时，优先级高者（如基于 Oldest-First 年龄优先级）获胜，失败者不被阻塞等待，而是被强制**偏转（Deflect）**至次优甚至远离目的地的空闲端口（即热土豆路由 Hot-Potato Routing）。
* **优势**：
  1. **极致的面积与静态热收益**：消除了全部输入 VC SRAM 与复杂的 VC 分配器（VC Allocator），路由器面积缩减 $35\%\sim 45\%$，显著降低了 3D 内部层的基础热耗散。
  2. **天然免疫存储转发死锁（Buffer Deadlock Free）**：由于微片永远在运动中，不存在“占有一个缓冲区并等待下一个缓冲区”的闭环等待条件。
* **3D 环境下的特殊劣势与物理冲突（深度批判）**：
  1. **跨层偏转代价的非对称放大（Asymmetric Vertical Deflection Penalty）**：在 2D 网格中，向 X 或 Y 方向偏转一跳的代价是对称的（额外增加 2 跳 Manhattan 距离）。但在 3D NoC 中，由于垂直通道带宽往往比水平链路窄（或采取稀疏 TSV 柱），一旦垂直端口（Up/Down）饱和，原本只需跨层 1 跳的 Flit 被偏转到水平方向；更糟糕的是，**如果水平方向拥塞导致一个本该在当前层传输的 Flit 被错误偏转到相邻层（Up/Down），该 Flit 不仅挤占了极其宝贵的垂直 TSV 带宽，还把负载和热量扩散到了原本无关的硅层，随后还必须再次竞争垂直通道返回正确层**。这种“跨层乒乓偏转（Cross-Tier Ping-Pong Deflection）”会导致动态翻转功耗在退化阶段反超有缓冲网络。
  2. **重负载饱和吞吐率塌缩与重组缓冲开销**：当网络注入率超过 $0.25\sim 0.35\ \text{flits/node/cycle}$ 时，偏转率激增；且按 Flit 粒度独立偏转会导致同一数据包的不同 Flit 乱序到达目的地，迫使接收端网络接口（NI）配置庞大的重排序与重组缓冲区（Reassembly Buffers），导致“缓冲区只是从路由器转移到了网卡，并未真正消失”。

#### (b) 3D 无缓冲环与层次化环网（3D Bufferless Ring / Hierarchical Ring-Pillar Topology）
* **工作机理**：在层内采用无缓冲单向/双向环（Bufferless Intra-tier Ring，或局部小环 + 全局环构成的 Hierarchy Ring），跨层通过稀疏垂直环或垂直总线柱互连。层内环上的节点遵循**在环流量优先（Ring-Traffic Priority）**：已在环上流动的 Flit 无需缓冲一路直通，本地节点仅在检测到环上空槽（Empty Slot）时才注入新 Flit。
* **优势**：
  1. **超简化的十字交叉路由器与超高主频**：环网节点仅为 Radix-3（Ring-In, Ring-Out, Local/Vertical），无需复杂的多端口置换网络与多维偏转逻辑，流水线可压缩至单周期（1-Cycle Hop）甚至半周期，轻松运行在 $3\sim 4\ \text{GHz}$ 以上。
  2. **杜绝层内无效偏转**：微片一旦注入层内环，必定沿确定性最短路径（或单向环路径）滑向目标节点或垂直柱入口，不会像 3D Deflection Mesh 那样在二维平面上随机游走。
* **劣势**：
  1. **环扩展性受限与跨层交汇点（Ring-Pillar Junction）缓冲悖论**：当单层核数超过 $8\sim 16$ 个时，纯环网的平均跳数 $\mathcal{O}(N)$ 急剧恶化；更重要的是，**在水平环与垂直柱的交汇处（Bridge Node），几乎不可能维持纯粹的“零缓冲”**——当垂直柱下行的 Flit 试图汇入正在满载旋转的水平环时，若水平环无空槽，下行 Flit 只能被迫绕垂直环继续空转（Vertical Ring Recirculation，极大浪费垂直功率）或在跨层桥接点引入微型跨层弹性 FIFO（Cross-Tier Bridge Buffer）。

### 3. 单片 3D 细粒度拆分拓扑（Monolithic 3D Partitioned / Sliced NoC）

当技术演进至单片 3D（M3D）或亚微米混合键合时，垂直通孔（ITV）节距缩小至 $50\sim 100\ \text{nm}$，密度达到百万级 $/ \text{mm}^2$。此时物理约束发生根本逆转：垂直连接不再稀缺，架构师无需再将整个路由器放置在单一层内，而是可以将**单个 2D/3D 路由器的微架构模块沿 Z 轴纵向切分（3D-Sliced Router）**——例如将 Crossbar 拆分为多层位片（Bit-Sliced Crossbar across Tiers），或将控制逻辑与数据通路分层放置。这种架构将水平长导线折叠进垂直维度，使 Crossbar 面积缩小 $40\%+$，延迟降低 $30\%+$，代表了超越传统“节点级 3D 拓扑”的微架构级三维融合。

### 4. 3D NoC 拓扑空间综合权衡矩阵

| 拓扑架构范式 | 路由器端口数 (Radix) | 物理面积与 KOZ 开销 | 零负载延迟 (Zero-Load Latency) | 重负载饱和吞吐率 | 热学与功耗特性 | 核心瓶颈与适用场景 |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **全连接对称 3D-Mesh** | $7\times 7$ | 极高（全节点 TSV 束 + $49$ 交叉点 Crossbar） | 中低（水平与垂直均逐跳流水） | 极高（双向全位宽垂直通道） | 差（中心节点与内部层静态/动态功耗叠加） | 仅适用于高密度混合键合或 TSV 节距极小、带宽需求极端均匀的同构多核系统 |
| **稀疏 TSV / 垂直动态总线混合 Mesh (Bus-Mesh Hybrid)** | $5\times 5$ 或 $6\times 6$ | 低（减少 $50\%\sim 75\%$ TSV 束，消除双垂直端口） | 极低（跨多层垂直单周期直达，消除中间层转发） | 中高（受限于垂直总线时分复用仲裁速率） | 良（消除中间层垂直转发翻转，柱位置可避开热源） | **当前 TSV 3D IC 的工程甜点（Sweet Spot）**，尤其契合多播密集型 Cache 一致性流量 |
| **3D 无缓冲偏转网格 (3D Deflection Mesh)** | $7\times 7$ (无输入 VC) | 极低（消除输入 SRAM/寄存器缓冲与 VC 分配器） | 极低（轻载下省去 VC 分配流水级） | 低（注入率 $>0.3$ 时因跨层偏转急剧退化） | 轻载极优，重载恶化（无效偏转引发动态翻转激增） | 适用于对面积与静态漏电极其敏感、工作负载呈现低平均注入率与突发特性的移动/边缘 3D 芯片 |
| **3D 层次化无缓冲环 (3D Bufferless / Light-Buffered Ring)** | $3\times 3$ (环节点) / $4\times 4$ (桥节点) | 低（极简交换逻辑，仅跨层桥接点需微缓冲） | 低（超高时钟频率，单周期跳步，但跳数较高） | 中（受限于环双剖面带宽与跨层桥注入竞争） | 优（路径可预测，无随机二维/三维偏转风暴） | 适用于单层中等规模（每层 $4\sim 16$ 核）的 3D 众核或 Chiplet 内局部互连子网 |
| **单片 3D 纵向切分网络 (M3D Bit-Sliced / Partitioned NoC)** | 逻辑 $5\times 5$ (物理跨层折叠) | 极优（无微米级 KOZ，利用纳米 ITV 缩短内部连线） | 极优（Crossbar 走线缩短 $50\%+$，单周期多跳） | 极高（超高密度层间垂直带宽） | 挑战极大（超薄层间介质氧化层导热差，热耦合极强） | 面向未来 Monolithic 3D 工艺的算存深度融合（Logic-on-Memory）架构 |

---

## 三、 3D 路由架构：死锁规避、非对称感知与热力学场的三角博弈

在 2D-Mesh 中，路由算法只需在“最小路径（Minimal Path）”、“拥塞均衡（Load Balancing）”与“转向模型无死锁（Turn-Model Deadlock Freedom）”之间寻找平衡。而在 3D NoC 中，由于**稀疏/故障 TSV 导致的拓扑非规则性、垂直串行化导致的延迟非对称性、以及三维温度场的非均匀性**，传统路由假设全面失效。

### 1. 维序路由（XYZ DOR）的崩溃与非规则垂直通道下的无死锁路由

在理想全连接 3D-Mesh 中，**XYZ 维序路由（Dimension-Order Routing）**要求数据包严格按照 $X \rightarrow Y \rightarrow Z$（或 $Z \rightarrow Y \rightarrow X$）顺序路由，由于维度之间呈严格偏序关系，通道依赖图（Channel Dependency Graph, CDG）不存在环路，仅需 1 个虚拟通道（VC）即可保证无死锁。

然而，在真实 3D NoC 中，以下三种情况会彻底摧毁 XYZ 路由：
1. **部分垂直连接（Partially Connected 3D NoC）**：出于降低 KOZ 面积的目的，架构师仅在部分节点部署垂直 Elevator 通道。此时当前节点可能根本没有 $Z$ 轴端口，数据包必须先在 $XY$ 平面路由至最近的 Elevator 节点，跨层（$Z$）后再在目标层的 $XY$ 平面路由至终点（即 $XY \rightarrow Z \rightarrow XY$）。
2. **TSV 制造缺陷或运行时热关断（Runtime Thermal Gating）**：某个垂直柱因过热被临时关闭，或因 TSV 键合失效被屏蔽，原本规则的拓扑退化为不规则三维图。
3. **三维跨层循环依赖死锁（3D Cross-Tier Cyclic Deadlock）**：一旦允许 $XY \rightarrow Z \rightarrow XY$ 路径，数据包在源层 $XY$ 平面占用通道并请求 $Z$ 轴通道，而到达目标层后又占用 $Z$ 轴出口并请求目标层 $XY$ 平面通道。若多个跨层流量在两个不同硅层之间形成方向相反的 $Z_1(\text{Up}) \rightarrow XY_{\text{top}} \rightarrow Z_2(\text{Down}) \rightarrow XY_{\text{bottom}} \rightarrow Z_1(\text{Up})$ 闭环，即使每一层内部采用了无死锁的 XY 路由或 West-First 转向模型，**跨层投影叠加后仍会形成三维环路死锁**。

为解决这一难题，体系结构界提出了三类代表性机制：

* **电梯优先路由（Elevator-First Routing）**：
  * **核心思想**：不限制哪些节点拥有垂直电梯（Elevator），从而完美兼容稀疏 TSV 拓扑与故障 TSV 重配置；但为了消除跨层环路，为每个层的水平网络分配 **2 个虚拟通道集合（$VC_0$ 与 $VC_1$）**。
  * **路由规则**：当数据包处于源层、前往目标 Elevator 的阶段（Pre-Elevator $XY$ phase），强制使用水平通道的 $VC_0$；一旦通过垂直 Elevator 到达目标层，在目标层前往最终目的地的阶段（Post-Elevator $XY$ phase），强制切换至 $VC_1$。由于依存关系严格单调（$VC_0(XY) \rightarrow Z \rightarrow VC_1(XY)$，绝不允许从 $VC_1$ 再次进入 $Z$ 轴或退回 $VC_0$），无论垂直电梯如何稀疏或非规则分布，均可在仅使用 2 个水平 VC 的代价下严格证明无死锁。
* **三维扩展转向模型与跨层无虚拟通道路由（如 MIRA 与 3D Turn Models）**：
  * **核心思想**：针对 VC 缓冲面积开销过大的痛点，通过对层内转向与跨层转向进行联合约束（例如在特定层级禁止负方向水平移动后转入垂直方向，或将所有垂直柱按某种哈密顿路径/生成树排序，限制低序号柱与高序号柱之间的双向依赖），实现在 **零额外 VC（Single-VC per Port）** 条件下支持部分连接 3D 拓扑的无死锁路由。其代价是牺牲了部分最短路径适应性（Minimal Path Adaptivity）。

### 2. 串行化与位宽失配感知路由（Serialization-Aware Cost Function）

在许多 TSV 受限的 3D 设计中，水平链路位宽为 $W_h = 128\text{ bits}$，而垂直 TSV 束被裁剪为 $W_v = 32\text{ bits}$（即 $4:1$ 串行化传输）。此时，一个单 Flit（128-bit）在水平方向传输仅需 1 个周期，但在通过垂直链路时会被拆分为 4 个 $32\text{-bit}$ 的子微片（Sub-flits / Phits），占用垂直通道连续 4 个时钟周期，并在排队等待时面临 4 倍的服务时间放大。

传统基于几何跳数（Hop Count）的最短路径路由假设 $\text{Cost}(X) = \text{Cost}(Y) = \text{Cost}(Z) = 1$，这会导致路由算法盲目选择包含多次跨层（或经由繁忙窄垂直通道）的路径。在非对称 3D NoC 中，自适应路由的边权代价函数必须重构为：

$$C_{i \rightarrow j} = \underbrace{T_{\text{pipe}} + \frac{W_{\text{flit}}}{W_{i \rightarrow j} \cdot f_{i \rightarrow j}}}_{\text{静态串行化与频率转换延迟}} + \underbrace{Q_{i \rightarrow j} \cdot \frac{W_{\text{flit}}}{W_{i \rightarrow j}}}_{\text{位宽加权的排队积压延迟}} + \underbrace{\lambda \cdot \Phi(T_j)}_{\text{目标节点热惩罚项}}$$

其中 $W_{i \rightarrow j}$ 为方向链路位宽，$Q_{i \rightarrow j}$ 为下游可用 Credit 反映的排队深度，$\Phi(T_j)$ 为目标层级/节点的温度势函数。这意味着：**当水平距离较短而垂直通道存在串行化积压时，在同层多绕 $2\sim 3$ 跳去寻找一个空闲的垂直柱，在端到端延迟上反而显著优于就近挤入拥塞的窄垂直通道**。

### 3. 热力学场与电学拥塞的双时间尺度协同路由（Thermal-Congestion Co-Routing）

3D 路由中最经典的陷阱是**“电学时间尺度（纳秒级）”与“热学时间尺度（毫秒级）”的严重失配**：
* 局部拥塞（Buffer Occupancy）在几个时钟周期（$\sim \text{ns}$）内剧烈波动；而硅片的温度场受热容（Thermal Capacitance）主导，时间常数在毫秒（$\sim \text{ms}$）量级。
* 如果路由算法仅根据实时温度绕开热点，由于温度下降极慢，大量流量会在长达数毫秒的时间内持续涌向同一条替代路径，在替代路径上制造出极端的电学拥塞与新的次生热点（Thermal Oscillation）。

高水平的 3D 路由架构采用**分层双时间尺度架构（Dual-Timescale Routing）**：
1. **宏观热势场引导（Macro-Timescale Thermal Potential Field，ms 级更新）**：由片上热传感器与操作系统/固件每隔数毫秒计算一次三维热阻网格，生成路由器的静态偏好权重——例如**散热器偏置路由（Heat-Sink-Biased / Downward Routing）**：对于需要同时跨越水平 $\Delta X, \Delta Y$ 与垂直 $\Delta Z$ 的数据包，不再机械执行先水平后垂直，而是**总是优先在靠近散热器的物理层（温度最低、漏电最小、远离内部热阻瓶颈的顶层）完成长距离水平 XY 传输，在最后一刻才通过垂直柱下潜至远离散热器的内部层**。
2. **微观电学反压自适应（Micro-Timescale Congestion Backpressure，ns 级每周期决策）**：在宏观热偏置划定的候选无死锁端口集合内，利用局部 VC 空闲度或跨层总线仲裁队列长度进行细粒度分流，确保不会因躲避高温而引发局部缓冲区溢出。

---

## 四、 3D 流控机制：跨越位宽失配、无缓冲偏转风暴与异构时钟域

流控（Flow Control）决定了微片如何在路由器之间交接缓冲区与链路使用权。在 3D NoC 中，物理层的非对称性直接冲击了经典的基于信用（Credit-Based Wormhole/VC）与无缓冲（Bufferless）流控假设。

### 1. 跨层位宽失配下的齿轮箱流控（Gearbox / Sub-Flit Flow Control）

当水平 $128\text{-bit}$ 链路对接垂直 $32\text{-bit}$ 串行 TSV（或反之）时，传统的“1 Flit = 1 Credit”机制面临粒度失配：
* **水平转垂直（Wide-to-Narrow Serialization）**：若在进入垂直端口前才进行串行化，上游水平输出端口会被连续锁定 4 个周期，导致整个水平 Crossbar 吞吐率被慢速垂直端口拖垮（Head-of-Line Blocking at Crossbar）。因此，必须在垂直输出端口处引入**解耦串行化缓冲（Serialization Gearbox FIFO）**：水平 Crossbar 以单周期 $128\text{-bit}$ 全速将微片推入垂直端口的 Gearbox 寄存器，立即释放水平开关；随后由 Gearbox 以 $32\text{-bit/cycle}$ 步进驱动 TSV。
* **垂直转水平（Narrow-to-Wide Deserialization）与蠕虫级切入（Sub-Flit Cut-Through）**：在接收层，若必须集齐 4 个 $32\text{-bit}$ 子微片（耗时 4 周期）拼成完整 $128\text{-bit}$ Flit 后才允许申请水平路由，则会平白增加 3 个周期的解串等待延迟。先进的 3D 流控将路由头信息（Header Info：目标坐标、VC ID、包类型）紧凑编码在**第 1 个 $32\text{-bit}$ 头子微片（Head Sub-Flit）**中——当第 1 个子微片跨层到达时，目标层路由器立即并行启动路由计算（RC）与虚通道/开关分配（VA/SA）；到第 4 个子微片到达并完成 $128\text{-bit}$ 拼接的同一周期，水平开关恰好配置完毕，实现**零额外解串周期惩罚的跨层流水线隐藏（Deserialization Latency Hiding）**。

### 2. 非对称缓冲分配与 3D 混合无缓冲流控（Asymmetric & Hybrid Buffering）

为什么纯粹的 3D 无缓冲网络（Pure 3D Bufferless NoC）在实际流片与高负载评测中往往表现挣扎？根本原因在于**水平链路与垂直链路的边际资源价值极不相等**。

在 3D 架构中，更深刻的设计洞察是**打破全网一致的流控模式，实施“水平轻缓冲/无缓冲 + 垂直强保护缓冲”的异构混合流控（Intra-Tier Bufferless / Light-Buffered + Inter-Tier Buffered Hybrid Flow Control）**：
* **禁止向垂直方向盲目偏转（Zero Unproductive Vertical Deflection）**：在层内采用无缓冲偏转路由以节省绝大部分 SRAM 面积，但**严格禁止将 Up/Down 垂直端口作为偏转逃生口（Deflection Port）**。只有真正需要跨层的数据包（Productive Vertical Traffic）才允许进入垂直通道，从而保护稀缺的 TSV 带宽与垂直热预算不被无效偏转微片污染。
* **跨层接口的微缓冲注入（Vertical Ejection/Injection Micro-Buffers）**：在垂直柱与水平无缓冲网络的交界处设置小容量高优先级 FIFO。当微片通过垂直 TSV 到达目标层时，若目标层水平环/网格正忙，微片暂存于跨层微缓冲中等待水平空槽，而**绝不将其打回原硅层**。这一“局部几十字节寄存器”的微小代价，可消除 $90\%$ 以上的跨层乒乓活锁（Cross-Tier Livelock），将网络饱和吞吐率提升 $45\%\sim 70\%$。

### 3. 异构 Die 跨时钟/电压域的信用往返延迟（Credit RTT）隐藏

在 3D 异构堆叠（如高频计算 Die 堆叠于低频存算/缓存 Die 之上）中，跨层链路两端处于不同时钟域，必须插入**双触发器同步器（2-FF Synchronizer）或异步双时钟 FIFO（Asynchronous CDC FIFO）**。
* **信用环路拉长（Credit Loop Inflation）**：在同步同构 2D NoC 中，下游释放缓冲区后，Credit 信号经 1~2 周期返回上游；而在跨层 CDC 接口中，正向数据传输经历 $2\sim 3$ 周期同步延迟，反向 Credit 信号传回又经历 $2\sim 3$ 周期同步延迟，若加上串行化周期，跨层链路的最小无气泡缓冲深度（Minimum Turnaround Buffer Depth to Avoid Bandwidth Starvation）从 $2\sim 3$ 个 Flit 暴增至 $8\sim 12$ 个 Flit。
* **投机跨层流控与准同步相位对齐（Mesochronous Phase-Adaptive Flow Control）**：对于共享同一参考时钟源但存在固定跨层延迟偏斜的 3D 堆叠，采用**相位自校准准同步接口（Phase-Detector-Based Mesochronous Receiver）**替代全异步握手，将跨层同步延迟压缩至亚周期（Sub-cycle）；同时在垂直仲裁器中引入**提前信用释放（Early Credit Release）**——一旦下游路由器完成垂直输入缓冲的开关分配（SA），无需等待 Flit 实际离开缓冲即可提前 2 个周期向上游层发送 Credit，精准抵消跨层反向同步延迟。

---

## 五、 稀缺资源调度：三维空间下的关键度感知与系统级协同

在 2D NoC 中，“资源调度”主要指路由器内部的局部开关仲裁（Switch Arbitration）。而在 3D NoC 中，由于物理约束的收紧，调度上升为对**四大全局稀缺资源**的联合优化：
1. **稀疏垂直通道时隙（Vertical Elevator Time-Slots）**
2. **三维局部热预算（Vertical Thermal Headroom / Power Envelope）**
3. **存储层垂直返回通道（Memory-to-Core Vertical Return Bandwidth）**
4. **跨层串行通道与共享总线周期（dTDMA Bus Turnaround Cycles）**

### 1. 垂直电梯通道的批处理与关键度感知调度（Criticality- & Batch-Aware Elevator Scheduling）

当多层共享垂直动态总线（dTDMA Pillar）或稀疏 TSV 柱时，传统的轮询仲裁（Round-Robin）存在两大缺陷：
* **总线方向切换气泡（Bus Turnaround Overhead）**：在共享垂直三态总线或双向复用 TSV 中，当驱动源从 Layer 0 切换至 Layer 2 时，为防止多驱动短路（Bus Contention）并等待三态门高阻恢复，必须插入 $1\sim 2$ 个周期的死区时间（Dead Cycle / Turnaround Bubble）。如果每传输 1 个 Flit 就按 Round-Robin 切换一次发送层，垂直通道的有效带宽利用率将跌破 $50\%$。
* **关键路径无差别对待（Criticality Blindness）**：在 3D 存算堆叠（Logic-on-Memory）中，垂直通道同时承载着对延迟极度敏感的**读缺失请求/缓存行关键文字（Critical Word First, CWF）**，以及对延迟不敏感但体量庞大的**脏缓存行写回（Dirty Writeback / Prefetch Stream）**。

高效的 3D 垂直资源调度器采取**“层粒度量子批处理 + 关键度抢占（Quantum-Batching with Criticality Pre-emption）”**机制：
1. **同层突发聚合（Tier-Level Burst Batching）**：一旦某一层获得垂直总线控制权，调度器允许该层连续发送最多 $K$ 个待传微片（或直到该层垂直发送队列排空），将总线切换气泡（Turnaround Bubble）分摊（Amortize）到连续多个 Flit 上，使垂直总线有效利用率恢复至 $85\%+$。
2. **非对称读写与指令停顿松弛度（Slack-Aware）抢占**：利用处理器核 ROB（Reorder Buffer）停顿状态或内存访问关键度标签（Criticality Tag），为导致核心流水线停顿的 L1/L2 Load Miss 赋予最高垂直优先级（High-Priority Elevator Slot），允许其打断后台写回流量的批处理窗口，优先穿越 Z 轴。
3. **远端跨层跳数补偿（3D Distance/Age Weighting）**：跨越 $\Delta Z = 3$ 层的流量一旦在垂直仲裁中落败，其重传或端到端延迟惩罚远高于同层局部流量；而在 3D Bufferless 混合网络中，给即将耗尽跨层微缓冲的微片赋予指数级跃升的仲裁权重（Golden/Silver Flit Escalation），是彻底杜绝跨层丢包或死锁的关键。

### 2. 热预算驱动的动态资源节流与“热感知暗硅”调度（Thermal-Budget Scheduling）

当 3D 芯片局部垂直热柱温度逼近阈值 $T_{\text{threshold}}$（如 $85^\circ\text{C}\sim 95^\circ\text{C}$）时，传统的反应式动态热管理（Reactive DTM，如直接切断过热路由器时钟）会引发灾难性的**网络分割（Network Partitioning）与拥塞级联扩散**——被关断路由器周围的在途微片全部卡死在相邻节点的输入缓冲区中，迅速通过反压（Backpressure）锁死整片三维网络。

面向 3D NoC 的主动式热预算调度（Proactive Thermal-Budget Scheduling）遵循**“排空—迁移—占空比降级”三步闭环**：
* **垂直热预算配额（Vertical Thermal Token Allocation）**：将每个垂直柱在单位时间窗口（如 $100\ \mu\text{s}$）内允许消耗的最大翻转次数建模为“热令牌（Thermal Tokens）”。靠近散热器的顶层路由器分配充裕令牌，而散热最差的底层/中间层路由器分配受限令牌。
* **渐进式占空比节流（Fine-Grained Duty-Cycling）与缓冲排空（Buffer Draining）**：当某层路由器热令牌耗尽时，不直接关断整个路由器，而是**先关闭其向非必要方向的新包接收权限（仅拒绝新 Header Flit，允许已在途的 Body/Tail Flit 继续排空通过）**，并将垂直通道的工作模式从全速连续传输降级为 $1:2$ 或 $1:4$ 占空比（Duty-Cycled Mode），在保障无死锁连通性的前提下平滑压降局部热流密度。

### 3. 前瞻洞察：3D NoC 研究的三大范式转移方向

站在 2026 年及未来的计算机体系结构前沿审视，传统的“在固定 3D-Mesh 上小修小补路由算法”已步入边际收益递减区。真正具备高影响力（ISCA / MICRO / HPCA / ASPLOS 级别）的研究突破正聚集在以下三个交叉维度：

1. **从“随机包交换”向“面向大模型的三维时空确定性调度（Spatiotemporal Software-Defined 3D NoC）”演进**：
   在 3D 堆叠 AI 加速器（如 3D HBM/SRAM + NPU 阵列）中，通信模式不再是传统多核 CPU 那种随机、不可预测的 Cache 一致性离散小包，而是高度确定、周期性极强的张量数据流与集合通信（All-Reduce, All-Gather, Halo Exchange）。在已知计算图（Computation Graph）的前提下，运行时硬件路由仲裁与虚通道缓冲显得冗余且低效。**由编译器在静态阶段联合求解“三维算子映射 + 垂直 TSV 时隙分配 + 无冲突无缓冲波形路由（Conflict-Free Scheduled Wavefront Routing）”**，让微片像脉动阵列（Systolic Array）一样精确踩在预设的垂直时隙上穿越三维空间，是彻底突破 3D 面积墙与功耗墙的终极路径之一。
2. **面向 3D Chiplet 与 UCIe-3D 的跨协议统一微架构（Coherent & Memory-Semantic 3D Fabric）**：
   随着先进封装将多个异构 Chiplet 在 2.5D/3D 空间内组合（如 Base Die 作为有源互连中介层 Active Interposer，上方堆叠多个 Compute/Cache Die），NoC 边界已延伸为 **NoIT（Network-on-Interposer-and-Tiers）**。如何在由有源底座（Active Base Die）构成的水平高速网络与混合键合构成的垂直网络之间，统一调度缓存一致性流量（CXL.cache / CHI）、内存语义访问（CXL.mem）与 DMA 块传输，并严格防止跨协议层与跨物理层的协议级死锁（Protocol-Level & Cross-Tier Deadlock），是当前工业界最迫切的架构难题。
3. **跨层模拟/混合信号与光电/无线三维互连融合**：
   当电学互连在水平长距离上遭遇 RC 极限、在垂直方向遭遇热通量极限时，利用底层或专用光学中介层（Photonic Interposer Tier）处理全局水平长距广播，结合密集 Cu-Cu / M3D 垂直短距电互连处理局部访存，构筑**“垂直电学超短距直通 + 水平光电无距离感跳跃”**的正交异构 3D NoC，将彻底改写片上通信的延迟-能耗标度律（Scaling Law）。

---

## 六、 结语

3D NoC 的研究本质，是一场**在固体物理、热力学与制造工艺划定的刚性边界内，重构计算机通信微架构的博弈**。脱离了 TSV 节距与 KOZ 面积税去谈 3D-Mesh 的高吞吐，或者脱离了垂直通道稀缺性与跨层乒乓代价去谈纯 3D 无缓冲偏转，都会沦为纸面上的数字游戏。唯有深刻把握**“垂直极短距但高稀缺、水平高密度但长延迟、热阻沿 Z 轴非对称累积”**这一核心物理图景，通过**稀疏/总线化混合拓扑、电梯优先与热偏置路由、位宽自适应混合流控、以及关键度与热预算协同调度**的跨层联合设计（Cross-Layer Co-Design），才能真正释放三维集成电路的算力潜能。

