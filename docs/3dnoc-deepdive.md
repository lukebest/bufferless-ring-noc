# 从物理第一性原理到跨层协同：3D NoC 的拓扑演进、路由流控与稀缺资源调度深度洞察

> **摘要**：随着集成技术向三维异构集成（TSV 堆叠、Cu-Cu 混合键合与单片 3D）演进，片上网络（Network-on-Chip, NoC）正经历从“二维平面均匀互连”向“三维非对称受限互连”的范式转移。早期研究往往将 3D NoC 理想化为 Z 轴对称扩展的 3D-Mesh，认为其天然具备更短的直径与更高的对分带宽（Bisection Bandwidth）。然而，工业界与体系结构研究的实践表明，**垂直互连节距（Pitch）与净空区（KOZ）开销、三维热通量叠加、跨层异构时钟/电压域失配以及垂直通道脆弱性**四大物理约束，从根本上重塑了 3D NoC 的设计空间。本文从底层物理约束出发，系统梳理 3D 拓扑（对称/稀疏 3D-Mesh、3D 无缓冲环与偏转网络、混合动态总线及单片 3D 拆分拓扑）的权衡边界，剖析非对称三维空间下的死锁规避路由、混合缓冲流控以及稀缺资源调度机制，并探讨面向 AI 算力堆叠与 3D Chiplet 的下一代微架构演进方向。文中引用的数据均注明来源；未注明来源的数值为笔者基于一阶模型的估算，并给出推导过程。

## 一、 物理第一性原理：打破“对称三维扩展”迷思的四大物理约束

在二维平面（2D IC）中，X 方向与 Y 方向的布线由交替走向的同类金属层承担，单位长度 RC 延迟相近，散热边界条件也基本均匀（整颗芯片通过同一背面与散热器接触）。因此，2D NoC 的微架构设计长期建立在**空间同质性（Spatial Homogeneity）**假设之上。然而，当芯片在垂直维度（Z 轴）堆叠时，水平与垂直方向在几何、电气与热学上呈现出强烈的非对称性，直接决定了上层拓扑、路由与流控的成败。

### 1. 垂直互连的几何与电气非对称性：低延迟与窄带宽的结构性悖论

在 3D 集成电路中，层间垂直互连技术经历了从微凸点（Micro-bump）与硅通孔（Through-Silicon Via, TSV），到高密度铜-铜混合键合（Cu-Cu Hybrid Bonding），再到单片三维层间通孔（Monolithic 3D Inter-Tier Via, M3D ITV）的代际演进。尽管不同工艺的几何尺度跨度极大，但在当前主流的 TSV 与 Die-to-Die 堆叠中，水平互连与垂直互连存在显著的**带宽密度倒挂**：

* **极短的物理距离**：堆叠中的减薄硅片（Thinned Die）厚度通常在 $10\sim 100\ \mu\text{m}$ 之间（TSV + 微凸点堆叠如 HBM 一般为数十微米；混合键合堆叠可以更薄，AMD 第一代 3D V-Cache 中的 CCD 被减薄至约 $20\ \mu\text{m}$），而水平方向上单个计算核或 Tile 的边长在 $1\sim 3\ \text{mm}$ 量级。这意味着 Z 轴跨越一层的物理距离比水平跨越一个 Tile 短一到两个数量级。在电气特性上，垂直信号无需中继器即可在单周期内跨越一层甚至多层（Multi-tier Single-Cycle Traversal）。
* **严苛的节距（Pitch）与净空区（KOZ）面积税**：传统 TSV 的直径在 $2\sim 10\ \mu\text{m}$ 之间，节距通常为 $5\sim 40\ \mu\text{m}$。由于铜与硅衬底的热膨胀系数（CTE）失配会在 TSV 周围产生机械应力场并改变载流子迁移率，必须在每个 TSV 周围留出不宜放置敏感晶体管的净空区（Keep-Out Zone, KOZ）。以一个双向 128-bit 全位宽垂直通道为例（数据 256 根，加上控制、时钟与冗余修复引脚约 300 根）做一阶估算：
  * 按含 KOZ 的有效节距 $10\sim 20\ \mu\text{m}$ 计，TSV 阵列约占 $300 \times (10\sim 20\ \mu\text{m})^2 \approx 0.03\sim 0.12\ \text{mm}^2$，对面积 $1\sim 4\ \text{mm}^2$ 的 Tile 约为 $1\%\sim 12\%$，并且会阻断该区域的层内全局布线通道；
  * 若接口通过微凸点键合（如 Intel 第一代 Foveros 约 $50\ \mu\text{m}$ 节距），同样 300 个接口需要约 $0.75\ \text{mm}^2$ 键合面积，相当于 $1\sim 4\ \text{mm}^2$ Tile 的 $19\%\sim 75\%$。**在微凸点堆叠中，“每个节点一束全宽垂直链路”在几何上基本不可行，这比 TSV 本身的 KOZ 更具决定性。**
* **寄生电容不是主要矛盾，接口电路才是**：单根微米级 TSV 的寄生电容约 $10\sim 50\ \text{fF}$，相当于 $50\sim 250\ \mu\text{m}$ 长的片内中间层金属线（约 $0.2\ \text{fF}/\mu\text{m}$）；而水平跨越一个 $1\sim 3\ \text{mm}$ 的 Tile 需要驱动约 $150\sim 1200\ \text{fF}$ 的导线电容（另加中继器）。按每比特 $CV^2$ 估算，跨一层的翻转能量通常**低于**水平跨越一个 Tile。垂直接口真正的电气代价在于接口电路：微凸点接口往往需要 ESD 保护、可测试性（DFT）电路与较强的驱动器，其电容与面积摊到每个引脚上；混合键合可以采用更轻量的 ESD 设计，这是其每比特能耗优势的重要来源之一。

因此，3D NoC 面临的核心物理约束是：**Z 轴在传播延迟与每比特能耗上都有优势，但垂直接口的数量受节距与面积限制而极度稀缺**。这一非对称性迫使架构师放弃“处处全连接、处处等位宽”的理想化假设。

| 互连维度与工艺形态 | 典型节距 (Pitch) | 单通道物理长度 | 寄生电容 (典型值) | 面积/布线侵入性 (KOZ) | 对 3D NoC 架构的核心约束 |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **层内水平金属互连 (2D Intra-Tier)** | $0.03\sim 0.1\ \mu\text{m}$（中间层） | $1000\sim 3000\ \mu\text{m}$ | $150\sim 400\ \text{fF/mm}$ | 主要占用金属层，硅面积开销仅来自中继器 | 延迟受限于 RC 常数与中继器级数，但水平布线带宽充裕 |
| **传统硅通孔 (TSV-based 3D)** | TSV 本体 $5\sim 40\ \mu\text{m}$；经微凸点键合时接口节距约 $25\sim 55\ \mu\text{m}$ | $10\sim 100\ \mu\text{m}$（取决于减薄厚度） | $10\sim 50\ \text{fF/via}$ | 高（存在机械应力 KOZ，穿透衬底） | 垂直接口高度稀缺，驱动稀疏拓扑、串行化与动态垂直总线 |
| **Cu-Cu 混合键合 (Face-to-Face / Face-to-Back)** | $1\sim 10\ \mu\text{m}$（量产约 $9\ \mu\text{m}$，如 AMD 3D V-Cache；研发已推进至 $1\ \mu\text{m}$ 量级） | $1\sim 10\ \mu\text{m}$（界面） | $1\sim 5\ \text{fF/pad}$ | 键合界面本身侵入性低；F2B 及多层堆叠仍需 TSV | 显著缓解接口密度瓶颈，但多层堆叠（>2 层）仍受限于穿透 TSV |
| **单片 3D 层间通孔 (Monolithic 3D ITV)** | $0.05\sim 0.2\ \mu\text{m}$ | $0.1\sim 0.5\ \mu\text{m}$ | $< 0.5\ \text{fF/via}$ | 极低（等同于局部通孔 Via） | 垂直密度基本不再是约束，允许路由器内部逻辑（缓冲/交叉开关）跨层拆分 |

### 2. 三维热通量叠加与垂直热耦合墙（Thermal Coupling Wall）

在 3D 堆叠结构中，通常只有一侧的芯片直接接触主散热器（Heat Sink），另一侧的主要散热通道只剩下封装基板。将各层自散热器一侧起编号为 $1, 2, \dots, N$（第 1 层紧贴散热器），记第 $i$ 层与第 $i-1$ 层（$i=1$ 时为散热器）之间的热阻为 $R_{\text{th}, i}$。在一维热传导近似下（忽略横向扩散与经封装基板的次级散热路径），流经 $R_{\text{th}, i}$ 的热流是第 $i$ 层及更远各层功耗之和，因此第 $k$ 层的稳态温升为：

$$\Delta T_k = \sum_{i=1}^{k} R_{\text{th}, i} \cdot \left( \sum_{j=i}^{N} P_j \right)$$

这一公式揭示了 3D NoC 的两个关键热学特征：
1. **功率密度的超线性热累积**：远离散热器的层不仅散热路径更长（热阻累加），其热量还必须穿过所有更近层的热阻，与这些层自身的发热叠加。在各层功耗与层间热阻均匀（$P_j = P$，$R_{\text{th}, i} = R$）的特例下，$\Delta T_N = R P \cdot N(N+1)/2$，即最远层温升随层数**二次增长**。实际中 $R_{\text{th}, 1}$（含导热界面材料 TIM 与散热器）往往远大于层间热阻，此时各层的基线温升主要由同一占地面积上的总功耗 $\sum P_j$ 决定，层间热阻决定层与层之间的温差；微凸点加底部填充胶（Underfill）的层间热阻明显大于混合键合界面，这一项在 TSV 堆叠中不可忽略。AMD 3D V-Cache 的演进是这一公式在工业界的直接体现：Zen 3/Zen 4 的 X3D 产品把 SRAM die 叠在 CCD 之上，核心区的热量须经结构硅传导至散热器，频率与电压受到限制；Zen 5 的 Ryzen 7 9800X3D 把 SRAM die 移到 CCD 下方，让发热最集中的计算 die 直接靠近散热器，从而换回频率余量。NoC 本身也不是可忽略的热源：在 Intel 80 核 Terascale 与 MIT RAW 原型中，片上网络分别约占系统功耗的 30% 与 40%（BLESS 论文引述的数据），其中缓冲器读写与 Crossbar 是主要贡献者。
2. **垂直热柱效应（Thermal Pillar Effect）**：在三维空间中，如果流量向网络几何中心聚集（如维序路由下的中心节点或高频使用的垂直 Elevator 通道），垂直对齐的多个路由器会同时高负载运转，形成贯穿多层硅片的“垂直热柱”。局部高温不仅使亚阈值漏电随温度近似指数上升、在散热余量不足时可能形成正反馈热失控（Thermal Runaway），还会加速 TSV 及键合界面的电迁移（Electromigration，其寿命按 Black 方程随温度指数下降），并使跨层链路出现温度诱导的传播延迟漂移（Thermal-Induced Delay Variation）。

### 3. 跨层异构工艺、时钟偏斜与电源完整性（PDN & Clocking Asymmetry）

现代 3D 架构日益走向**异构堆叠（Heterogeneous 3D Integration）**：AMD 3D V-Cache 用 7nm SRAM die 与 N7/N5/N4 计算 die 混合键合；Intel Lakefield 的 Foveros 将 10nm 计算 die 堆叠在 22FFL 基底 die 之上，基底承担 I/O 等功能。这种异构性带来两类电气挑战：
* **跨层时钟分布网络（3D CDN）偏斜**：不同层级的晶体管速度、温度梯度与供电电压波动不同，且不同工艺的 PVT 角相互独立，维持全芯片跨层同步时钟需要跨层时钟树的偏斜补偿（如 DLL 去偏斜）或对称 3D H-Tree，同时受制于时钟 TSV 的数量与位置。工程上往往采用**全局异步局部同步（GALS）**或**准同步（Mesochronous，同频不同相）**跨层接口。
* **供电网络（PDN）压降与同时开关噪声（SSN）**：远离封装基板的芯片，其电源电流必须穿过下层芯片的供电 TSV 或键合点输送。当高带宽垂直数据通道的大量驱动器同时翻转时，瞬态电流流经供电 TSV/凸点的寄生电感，产生 $L\,\mathrm{d}i/\mathrm{d}t$ 噪声（地弹与电源塌陷），叠加局部 IR-Drop，限制了单个垂直束在同一时钟沿允许同时翻转的最大位宽。

### 4. 垂直通道脆弱性与良率耦合（Defect Vulnerability & Yield Coupling）

片内水平金属互连的失效率极低，而垂直 TSV 及键合界面在制造过程中容易出现空洞（Voiding）、对准偏移（Misalignment）、氧化层针孔（Pinhole）导致的漏电以及热循环微裂纹。堆叠后的良率近似为各层裸片良率与各键合界面良率的乘积，任何一层的缺陷都会拖累整个堆叠。工业界的第一道防线是物理层冗余：冗余 TSV 与通道修复（如 HBM 的 Lane Repair）可以屏蔽少量制造缺陷。但冗余只能覆盖有限数量的缺陷，无法覆盖成簇缺陷与运行期老化失效；若 3D NoC 的拓扑与路由算法假设所有节点均具备完好的垂直通道，剩余缺陷将直接使对应的跨层路径失效。因此，**物理层的不完美性要求拓扑与路由对非均匀、残缺的垂直连通图（Irregular Vertical Connectivity）具备原生适应能力**。

---

## 二、 3D 拓扑空间演进：在面积、延迟、带宽与热耗散之间重绘权衡边界

面对上述四大物理约束，在 TSV 工艺下简单将 2D 拓扑沿 Z 轴复制并全连接的设计，已被大量研究指出在面积效率与热学上代价过高。学术界与工业界围绕 **全连接对称 3D-Mesh、部分连接/混合总线 3D-Mesh、3D 无缓冲环与偏转拓扑（3D Bufferless Ring / Deflection）、以及单片 3D 细粒度拓扑** 展开了持续的探索。

### 1. 对称全连接 3D-Mesh vs. 柱状稀疏/动态总线混合拓扑（Sparse-Pillar / dTDMA Bus-Mesh Hybrid）

* **对称全连接 3D-Mesh（Symmetric 3D-Mesh）**：
  * **微架构特征**：每个层内维持 2D-Mesh 连接，每个节点均配备向上（Up）与向下（Down）双向垂直链路。路由器端口数（Radix）从 2D 的 5 端口（N, S, E, W, Local）增加至 **7 端口（N, S, E, W, Up, Down, Local）**。
  * **核心优势**：拓扑高度规整，网络直径从 $\mathcal{O}(N^{1/2})$ 降至 $\mathcal{O}(N^{1/3})$，对分带宽在垂直方向充裕；在 Mesh（非 Torus）上，维序路由（XYZ DOR）无需额外虚拟通道即可无死锁。
  * **物理劣势**：其一，Crossbar 的面积与功耗随端口数近似二次增长（$5\times 5 = 25$ 个交叉点增至 $7\times 7 = 49$ 个，约为 1.96 倍），VC/开关分配器的复杂度同样随端口数上升，仲裁关键路径拉长，拖累主频；其二，每个 Tile 都要打穿全位宽 TSV 束，带来上一节估算的 KOZ 与键合面积损失；其三，Z 轴层数通常很小（逻辑堆叠多为 $2\sim 4$ 层，HBM 等存储堆叠可达 $8\sim 16$ 层，而 X/Y 维度常为 $8\sim 64$），垂直短距离本无需逐跳寄存，在每一层都执行“入缓冲—路由计算—VC 分配—开关分配—跨层传输”，会把仅数十皮秒的物理飞行时间人为膨胀为 $\Delta Z \times (3\sim 4)$ 个时钟周期的路由器流水线延迟。

* **非对称混合拓扑：2D-Mesh + 垂直动态时分复用总线（2D-Mesh with Vertical dTDMA Pillars）与部分连接 3D-NoC**：
  * **微架构特征**：顺应“Z 轴层数少、物理距离极短（单周期可贯穿全栈 $2\sim 4$ 层）、但垂直面积贵”的物理特性，将垂直链路从“逐跳点对点连接”改造为**贯穿多层的共享垂直通道（Dynamic Time-Division Multiplexed Vertical Bus / Pillar）**，并且仅在部分网格节点（Sparse Vertical Pillars）部署。该思路的代表性工作是 Li 等人在 ISCA 2006 提出的 NoC-Bus 混合结构。
  * **核心优势**：跨任意多层（如 Layer 0 直达 Layer 3）仅需 **1 次垂直总线仲裁 + 1 个周期物理传输**，消除了中间层路由器的转发流水线延迟与动态缓冲功耗；路由器端口数回落至 **6 端口**（单一垂直双向端口接入共享柱）或在非柱节点保持 **5 端口**，大幅削减 KOZ 与 Crossbar 面积。
  * **核心劣势**：垂直总线在同一时刻仅允许一个层级的发送器驱动（但天然支持单周期向多层广播/多播），因此**一根柱的总带宽由所有层共享、不随层数增长**；高并发跨层流量下垂直仲裁器（Centralized/Distributed Pillar Arbiter）易成为争用瓶颈。此外，非均匀的垂直柱分布打破了拓扑对称性，显著增加了无死锁路由的设计复杂度（见第三节）。

### 2. 3D 无缓冲拓扑：3D Bufferless Ring 与 3D 偏转网络（3D Deflection Mesh）

在 2D NoC 中，输入缓冲在面积与功耗中的占比就已经很显著：TRIPS 原型中输入缓冲约占片上网络面积的 75%（BLESS 论文引述），CHIPPER 论文的有缓冲基线中缓冲约占路由器面积的 35%；具体比例随 VC 数与缓冲深度变化很大。在散热受限的 3D 内部层，消除输入缓冲具有很强的工程吸引力。由此催生了两条无缓冲（Bufferless）演进路线：

#### (a) 3D 偏转网格（3D Deflection Mesh：将 BLESS / CHIPPER 等 2D 偏转路由器扩展到三维）
* **工作机理**：彻底移除输入 FIFO 缓冲，仅保留流水线锁存器（Pipeline Registers）。偏转路由成立的前提是**每周期到达的网络 Flit 数不超过网络输出端口数**：内部节点有 6 个网络端口（N, S, E, W, Up, Down），顶层与底层节点各少一个垂直端口，但相应地也少一个输入，因此不变式在边界上依然成立；本地注入只能在当周期存在空闲输出时进行。当两个 Flit 同时竞争同一个最优输出端口（Productive Port）时，优先级高者获胜，失败者不被阻塞等待，而是被强制**偏转（Deflect）**至非最优的空闲端口（即热土豆路由 Hot-Potato Routing）。
* **优势**：
  1. **面积与静态功耗收益**：消除了输入 VC 缓冲与 VC 分配器。2D 中 BLESS 报告缓冲面积需求降低约 60%、网络能耗平均降低约 40%；CHIPPER 报告路由器面积相对有缓冲基线降低 36.2%。在 3D 内部层，这部分收益直接转化为热余量。
  2. **天然无缓冲死锁（Buffer Deadlock Free）**：由于微片永远在运动中，不存在“占有一个缓冲区并等待下一个缓冲区”的闭环等待条件。代价是把死锁问题换成了活锁（Livelock）问题，需要显式的优先级机制保证每个 Flit 最终送达，例如 BLESS 的最老优先（Oldest-First）或 CHIPPER 的 Golden Packet。
* **3D 环境下的特殊劣势与物理冲突**：
  1. **跨层偏转代价的非对称放大（Asymmetric Vertical Deflection Penalty）**：在 2D 网格中，向 X 或 Y 方向偏转一跳的代价是对称的（额外增加 2 跳 Manhattan 距离）。但在 3D NoC 中，垂直通道往往比水平链路窄（或仅存在于稀疏的 TSV 柱上）。一旦垂直端口发生争用，原本只需跨层 1 跳的 Flit 会被偏转到水平方向；更糟糕的是，**如果一个本该在当前层传输的 Flit 被偏转到相邻层（Up/Down），它不仅挤占了宝贵的垂直 TSV 带宽，还把负载和热量扩散到原本无关的硅层，随后还必须再次竞争垂直通道返回正确层**。笔者将这种现象称为“跨层乒乓偏转（Cross-Tier Ping-Pong Deflection）”。2D 研究（BLESS）已观察到高负载下偏转网络的能耗会反超有缓冲网络；可以推断，跨层偏转会让这一拐点提前到来。
  2. **重负载饱和吞吐率塌缩与重组缓冲开销**：随注入率升高，偏转率快速上升，饱和吞吐率显著低于同规模有缓冲网络（具体数值随网络规模与流量模式变化）。此外，按 Flit 粒度独立偏转会导致同一数据包的不同 Flit 乱序到达，迫使接收端网络接口（NI）配置重组缓冲区（Reassembly Buffers）；CHIPPER 指出，缺乏端到端流控时重组缓冲需要按最坏情况配置才能避免死锁，并为此提出了 Retransmit-Once 协议。换言之，“缓冲区可能只是从路由器转移到了网卡”。

#### (b) 3D 无缓冲环与层次化环网（3D Bufferless Ring / Hierarchical Ring-Pillar Topology）
* **工作机理**：在层内采用无缓冲单向/双向环（Bufferless Intra-tier Ring，或由局部小环 + 全局环构成的层次化环），跨层通过稀疏垂直环或垂直总线柱互连。层内环上的节点遵循**在环流量优先（Ring-Traffic Priority）**：已在环上流动的 Flit 无需缓冲一路直通，本地节点仅在检测到环上空槽（Empty Slot）时才注入新 Flit。Intel 客户端处理器的环形互连同样采用环上流量优先的设计。
* **优势**：
  1. **极简的环节点与高主频**：单向环节点等效于 $2\times 2$ 交换（环入/本地注入 → 环出/本地弹出），双向环节点为 $3\times 3$（顺时针、逆时针、本地），跨层桥节点再增加一个垂直端口。环节点无需复杂的多端口置换网络与多维偏转逻辑，每站流水线可以压缩到 1 个周期，因而容易与核心或 uncore 时钟同频运行。
  2. **大幅减少层内无效移动**：微片一旦注入层内环，就沿确定方向前往目标节点或垂直柱入口，不会像 3D Deflection Mesh 那样在二维平面上随机游走。唯一的非生产性移动来自目的地弹出失败后的绕环（Ring Circulation）。
* **劣势**：
  1. **环扩展性受限**：纯环网的平均跳数为 $\mathcal{O}(N)$（双向环约 $N/4$），当单层节点数超过 $8\sim 16$ 个时迅速恶化。工业界的轨迹印证了这一点：Intel 服务器处理器在 Haswell-EP / Broadwell-EP 的高核数版本中已采用“两个环 + 环间缓冲交换器”，到 Skylake-SP 则改用 Mesh。
  2. **跨层交汇点（Ring-Pillar Junction）缓冲悖论**：**在水平环与垂直柱的交汇处（Bridge Node），几乎不可能维持纯粹的“零缓冲”**。当垂直柱下行的 Flit 试图汇入满载旋转的水平环时，若水平环无空槽，下行 Flit 要么被迫在垂直环上继续绕行（Vertical Ring Recirculation，浪费垂直带宽与功耗；若垂直方向是总线而非环，则连这条退路也没有），要么在桥接点引入小容量的跨层弹性 FIFO（Cross-Tier Bridge Buffer）。2D 层次化环的研究（HiRD，SBAC-PAD 2014）得出了同样的结论：局部环与全局环之间的桥接路由器需要少量缓冲，并配合偏转与防饥饿机制。上文 Intel 的环间“缓冲交换器”则是工业界的对应实践。

### 3. 单片 3D 细粒度拆分拓扑（Monolithic 3D Partitioned / Sliced NoC）

将路由器沿 Z 轴拆分的思想在 TSV 时代就已出现：MIRA（ISCA 2008）提出了多层路由器架构（Multi-layered Router），把路由器的数据通路按层切分。但 TSV 的密度限制了切分粒度。当技术演进至单片 3D（M3D）时，层间通孔（ITV）节距缩小至 $50\sim 100\ \text{nm}$，理论密度可达 $10^8/\text{mm}^2$ 量级，比 $9\ \mu\text{m}$ 节距的混合键合（约 $1.2\times 10^4/\text{mm}^2$）高约四个数量级，比 $1\ \mu\text{m}$ 节距的混合键合（$10^6/\text{mm}^2$）也高约两个数量级。此时物理约束发生根本逆转：垂直连接不再稀缺，架构师可以将**单个路由器的微架构模块沿 Z 轴纵向切分（3D-Sliced Router）**，例如将 Crossbar 拆分为多层位片（Bit-Sliced Crossbar across Tiers），或将控制逻辑与数据通路分层放置。一阶估算如下：矩阵式 Crossbar 的宽和高都正比于端口数 $P$ 与位宽 $W$ 的乘积 $P\cdot W$；若按位均分到 2 层，每层的宽和高都减半，单层占地面积约降为原来的 1/4，最长走线约减半。由于 Crossbar 延迟以导线为主，其延迟随之显著下降。这代表了超越传统“节点级 3D 拓扑”的微架构级三维融合。

### 4. 3D NoC 拓扑空间综合权衡矩阵

下表为定性比较，其中的数值来自上文的估算或引用。

| 拓扑架构范式 | 路由器端口数 (Radix) | 物理面积与 KOZ 开销 | 零负载延迟 (Zero-Load Latency) | 重负载饱和吞吐率 | 热学与功耗特性 | 核心瓶颈与适用场景 |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **全连接对称 3D-Mesh** | $7\times 7$ | 极高（全节点 TSV 束 + $49$ 交叉点 Crossbar） | 中低（水平与垂直均逐跳流水） | 高（双向全位宽垂直通道） | 差（中心节点与内部层静态/动态功耗叠加） | 仅适用于高密度混合键合或 TSV 节距极小、带宽需求均匀的同构多核系统 |
| **稀疏 TSV / 垂直动态总线混合 Mesh (Bus-Mesh Hybrid)** | $5\times 5$ 或 $6\times 6$ | 低（垂直柱数量可降至节点数的 $1/4\sim 1/2$，消除双垂直端口） | 低（跨多层垂直单周期直达，消除中间层转发） | 中（一根柱的带宽由所有层共享，不随层数增长） | 良（消除中间层垂直转发翻转，柱位置可避开热源） | 研究中常见的 TSV 工艺折中方案，天然支持广播/多播，适合 Cache 一致性流量 |
| **3D 无缓冲偏转网格 (3D Deflection Mesh)** | $7\times 7$ (无输入 VC) | 极低（消除输入缓冲与 VC 分配器） | 低（轻载下省去 VC 分配流水级） | 低（高注入率下因跨层偏转快速退化） | 轻载极优，重载恶化（无效偏转引发动态翻转激增） | 适用于对面积与静态漏电极其敏感、平均注入率低且呈突发特性的移动/边缘 3D 芯片 |
| **3D 层次化无缓冲环 (3D Bufferless / Light-Buffered Ring)** | 双向环节点 $3\times 3$ / 跨层桥节点 $4\times 4$ | 低（极简交换逻辑，仅跨层桥接点需微缓冲） | 中低（每跳 1 周期、频率高，但平均跳数较多） | 中（受限于环的对分带宽与跨层桥注入竞争） | 优（路径可预测，无随机二维/三维偏转风暴） | 适用于单层中等规模（每层 $4\sim 16$ 个节点）的 3D 众核或 Chiplet 内局部互连子网 |
| **单片 3D 纵向切分网络 (M3D Bit-Sliced / Partitioned NoC)** | 逻辑 $5\times 5$ (物理跨层折叠) | 极优（无微米级 KOZ，利用纳米 ITV 缩短内部连线） | 极低（2 层位片切分时 Crossbar 走线约减半） | 极高（超高密度层间垂直带宽） | 挑战极大（单位占地面积功率密度成倍增加，上层有源层极薄、横向热扩散能力差） | 面向未来 Monolithic 3D 工艺的算存深度融合（Logic-on-Memory）架构 |

---

## 三、 3D 路由架构：死锁规避、非对称感知与热力学场的三角博弈

在 2D-Mesh 中，路由算法只需在“最小路径（Minimal Path）”、“拥塞均衡（Load Balancing）”与“转向模型无死锁（Turn-Model Deadlock Freedom）”之间寻找平衡。而在 3D NoC 中，由于**稀疏/故障 TSV 导致的拓扑非规则性、垂直链路位宽受限导致的延迟非对称性、以及三维温度场的非均匀性**，传统路由假设不再成立。

### 1. 维序路由（XYZ DOR）的失效与非规则垂直通道下的无死锁路由

在理想全连接 3D-Mesh 中，**XYZ 维序路由（Dimension-Order Routing）**要求数据包严格按照 $X \rightarrow Y \rightarrow Z$（或 $Z \rightarrow Y \rightarrow X$）顺序路由。由于维度之间存在固定的全序，通道依赖图（Channel Dependency Graph, CDG）不存在环路，仅需 1 个虚拟通道（VC）即可保证无死锁。

然而，在真实 3D NoC 中，有两类情况会使 XYZ 路由无法直接使用：
1. **部分垂直连接（Partially Connected 3D NoC）**：出于降低 KOZ 面积的目的，架构师仅在部分节点部署垂直 Elevator 通道。此时当前节点可能根本没有 $Z$ 轴端口，数据包必须先在 $XY$ 平面路由至某个 Elevator 节点，跨层（$Z$）后再在目标层的 $XY$ 平面路由至终点（即 $XY \rightarrow Z \rightarrow XY$）。
2. **TSV 制造缺陷或运行时热关断（Runtime Thermal Gating）**：某个垂直柱因过热被临时关闭，或因键合失效被屏蔽，原本规则的拓扑退化为不规则三维图。

这两种情况都会引入 $XY \rightarrow Z \rightarrow XY$ 路径，并由此带来**三维跨层循环依赖死锁（3D Cross-Tier Cyclic Deadlock）**：数据包在源层 $XY$ 平面占用通道并请求 $Z$ 轴通道，到达目标层后又占用 $Z$ 轴出口并请求目标层 $XY$ 平面通道。在单 VC 条件下，若多个跨层流量在两个硅层之间形成方向相反的 $Z_1(\text{Up}) \rightarrow XY_{\text{top}} \rightarrow Z_2(\text{Down}) \rightarrow XY_{\text{bottom}} \rightarrow Z_1(\text{Up})$ 闭环，即使每一层内部都采用了无死锁的 XY 路由，**经由 Z 跳引入的“Y 之后再走 X”依赖在跨层投影叠加后仍会形成环路**。

为解决这一问题，体系结构界提出了两类代表性机制：

* **电梯优先路由（Elevator-First Routing，Dubois 等，IEEE TC 2013）**：
  * **核心思想**：不限制哪些节点拥有垂直电梯（Elevator），从而兼容任意稀疏 TSV 布局与故障 TSV 重配置；为了打破跨层环路，在水平（X, Y）方向使用 **2 个虚拟通道**，垂直方向只需 1 个。
  * **路由规则**：两个 VC 构成两个虚拟网络，**按数据包的垂直方向划分**：需要上行的数据包在源层与目标层的所有水平跳上都使用上行虚拟网络，需要下行的数据包使用下行虚拟网络。在每个虚拟网络内，数据包所在层的编号单调变化，层内又是无环的 XY 路由，因此跨层依赖不可能闭合成环。原文证明了该算法对任意层内拓扑形状、任意 TSV 数量与位置均无死锁、无活锁。
  * **一个等价的思考角度**：按“电梯前 / 电梯后”两个阶段划分 VC（源层水平段用 $VC_0$，目标层水平段用 $VC_1$），依赖链 $VC_0(XY) \rightarrow Z \rightarrow VC_1(XY)$ 同样单调，也能证明无死锁。两种划分都是在用 VC 把“跨层后的水平段”与“跨层前的水平段”解耦；区别在于负载如何在两个虚拟网络之间分布。
* **无额外虚拟通道的部分连接路由（如 Lee & Choi，NOCS 2013；以及其后的 Redelf）**：
  * **核心思想**：针对 VC 缓冲面积开销，这类算法通过约束**电梯的选择规则**（以及配套的层内转向限制）来切断跨层环路，从而在**每端口单 VC** 条件下实现部分连接 3D 拓扑的无死锁路由。其代价是牺牲部分路径多样性：某些源-目的对不能使用最近的电梯，路径可能变成非最短，电梯负载也更难均衡。

### 2. 串行化与位宽失配感知路由（Serialization-Aware Cost Function）

垂直链路并不一定比水平链路窄：混合键合的接口密度通常足以支撑全宽垂直链路，此时不存在串行化带来的服务时间放大，但稀疏垂直柱上的排队仍会使下文代价函数中的排队项起作用。但在 TSV 或微凸点受限的设计中，架构师常常被迫裁剪垂直位宽。例如水平链路位宽为 $W_h = 128\text{ bits}$，而垂直 TSV 束被裁剪为 $W_v = 32\text{ bits}$（即 $4:1$ 串行化传输）。此时，一个 128-bit 的 Flit 在水平方向传输仅需 1 个周期，但通过垂直链路时会被拆分为 4 个 $32\text{-bit}$ 的子微片（Sub-flits / Phits），连续占用垂直通道 4 个时钟周期，排队时每个 Flit 的服务时间也放大为 4 倍。

传统基于几何跳数（Hop Count）的最短路径路由假设 $\text{Cost}(X) = \text{Cost}(Y) = \text{Cost}(Z) = 1$，这会导致路由算法盲目选择包含多次跨层（或经由繁忙窄垂直通道）的路径。在非对称 3D NoC 中，自适应路由的边权代价可以重构为（统一以时间为单位）：

$$C_{i \rightarrow j} = \underbrace{T_{\text{pipe}} + \frac{W_{\text{flit}}}{W_{i \rightarrow j} \cdot f_{i \rightarrow j}}}_{\text{流水线与串行化延迟}} + \underbrace{Q_{i \rightarrow j} \cdot \frac{W_{\text{flit}}}{W_{i \rightarrow j} \cdot f_{i \rightarrow j}}}_{\text{位宽加权的排队延迟}} + \underbrace{\lambda \cdot \Phi(T_j)}_{\text{目标节点热惩罚项}}$$

其中 $W_{i \rightarrow j}$ 与 $f_{i \rightarrow j}$ 分别为该方向链路的位宽与时钟频率，$Q_{i \rightarrow j}$ 为排队深度（以 Flit 计，可由下游缓冲深度减去剩余 Credit 得到），$\Phi(T_j)$ 为目标层级/节点的温度势函数，$\lambda$ 为热惩罚权重。

这个代价函数可以给出一个可检验的判据。设绕行到另一根垂直柱需多走 $d$ 跳，每跳延迟为 $t_h$ 个周期（路由器流水线加链路，通常 $2\sim 4$ 个周期）；就近的窄垂直通道前方积压 $Q$ 个 Flit，每个 Flit 的服务时间为 $s = W_h/W_v = 4$ 个周期。那么当 $Q \cdot s > d \cdot t_h$ 时绕行更优。取 $d = 2\sim 3$、$t_h = 2\sim 4$，得到阈值 $Q \gtrsim 1\sim 3$ 个 Flit。也就是说，**只要窄垂直通道前排队超过约 1~3 个 Flit，在同层多绕 2~3 跳去寻找空闲垂直柱，端到端延迟就可能更低**。Elevator-First 这类不限定电梯位置的算法，恰好为这种电梯选择留出了无死锁的自由度。

### 3. 热力学场与电学拥塞的双时间尺度协同路由（Thermal-Congestion Co-Routing）

3D 路由中最经典的陷阱是**“电学时间尺度（纳秒级）”与“热学时间尺度（毫秒级）”的严重失配**：
* 局部拥塞（Buffer Occupancy）在几个时钟周期（$\sim \text{ns}$）内剧烈波动；而硅片的温度场受热容（Thermal Capacitance）主导，局部热点的时间常数在百微秒到毫秒量级。
* 如果路由算法仅根据实时温度绕开热点，由于温度变化极慢，大量流量会在长达数毫秒的时间内持续涌向同一条替代路径，在替代路径上制造出电学拥塞与新的次生热点（Thermal Oscillation）。

更合理的 3D 路由架构采用**分层双时间尺度架构（Dual-Timescale Routing）**：
1. **宏观热势场引导（Macro-Timescale Thermal Potential Field，ms 级更新）**：由片上热传感器读数结合热模型，每隔数毫秒估计一次三维温度场，生成路由器的静态偏好权重。其代表是**朝散热器方向的偏置路由**：Chao 等（NOCS 2010）在热沉位于底层的模型下提出 Downward Routing，把水平段尽量迁移到靠近散热器的层上完成，跨层流量在最后才通过垂直柱进入远离散热器的内部层。这一策略有两项不可忽视的代价：
   * 若源层与目的层都不是最靠近散热器的层，数据包需要额外的“先靠近散热器、再返回”的垂直跳，消耗的正是最稀缺的垂直带宽。较保守的变体是只在源层与目的层之间选择更靠近散热器的一层完成水平段，从而不增加垂直跳数。
   * 水平流量集中到少数几层会在这些层形成新的拥塞，Chao 等的后续工作（TTAR）与按概率选择过渡层的 DRTL 等方法正是为缓解这一点而提出。此外，$Z \rightarrow XY \rightarrow Z$ 的路径形态与上文 $XY \rightarrow Z \rightarrow XY$ 不同，其无死锁性需要重新分析，不能直接沿用 Elevator-First 的结论。
2. **微观电学反压自适应（Micro-Timescale Congestion Backpressure，ns 级每周期决策）**：在宏观热偏置划定的候选无死锁端口集合内，利用局部 VC 空闲度或跨层总线仲裁队列长度进行细粒度分流，确保不会因躲避高温而引发局部拥塞。

---

## 四、 3D 流控机制：非对称缓冲分配与混合无缓冲流控

流控（Flow Control）决定了微片如何在路由器之间交接缓冲区与链路使用权。在 3D NoC 中，水平与垂直资源的非对称性直接冲击了无缓冲（Bufferless）流控“全网同质”的假设。

纯粹的 3D 无缓冲网络在高负载评测中往往表现挣扎，根本原因在于**水平链路与垂直链路的边际资源价值极不相等**：同样一次偏转，落在水平方向只是多走两跳，落在垂直方向则消耗了最稀缺的资源。

由此引出一个设计方向：**打破全网一致的流控模式，实施“水平轻缓冲/无缓冲 + 垂直强保护缓冲”的异构混合流控（Intra-Tier Bufferless / Light-Buffered + Inter-Tier Buffered Hybrid Flow Control）**：
* **禁止向垂直方向偏转（Zero Unproductive Vertical Deflection）**：在层内采用无缓冲偏转路由以节省大部分缓冲面积，但**禁止将 Up/Down 垂直端口作为偏转逃生口（Deflection Port）**。只有真正需要跨层的数据包（Productive Vertical Traffic）才允许进入垂直通道，从而保护稀缺的 TSV 带宽与垂直热预算不被无效偏转微片占用。
* **跨层接口的微缓冲（Vertical Ingress Micro-Buffers）不是可选优化，而是正确性条件**：禁止垂直偏转会破坏偏转路由“输入数 ≤ 可用输出数”的不变式。考虑一个内部节点：4 个水平输入各到达一个 Flit，同时有 1 个已到达目标层的 Flit 从垂直方向进入，它们都只能使用 4 个水平输出。此时 5 个 Flit 争用 4 个合法输出，至少有一个无处可去。因此，必须在垂直输入侧设置小容量 FIFO：经垂直 TSV 到达目标层的微片，若目标层水平环/网格正忙，就暂存于微缓冲中等待水平空槽，而**不将其打回原硅层**。这又带来两个连锁要求：
  1. 微缓冲满时，垂直链路必须能向上游反压（Credit 或 On/Off），因此垂直链路本身变成了有流控的有缓冲链路，这也是“混合”一词的真实含义；
  2. 层内在环/在网流量享有优先权，微缓冲中的微片可能被无限期饿死，因此需要防饥饿机制（见第五节的优先级升级）。
* **收益的量化需要仿真**：2D 的 MinBD（NOCS 2012）已表明，少量侧缓冲（Side Buffer）即可显著减少偏转并改善能效；但在 3D 跨层接口上，微缓冲深度、饱和吞吐与能耗之间的具体关系，笔者尚未看到公开文献给出统一数据，需要结合目标流量用周期级仿真验证。

---

## 五、 稀缺资源调度：三维空间下的关键度感知与热预算协同

在 2D NoC 中，“资源调度”主要指路由器内部的局部开关仲裁（Switch Arbitration）。而在 3D NoC 中，由于物理约束的收紧，调度上升为对**三类全局稀缺资源**的联合优化：
1. **垂直通道带宽**：包括稀疏垂直柱的时隙、窄位宽垂直链路（若采用串行化）的传输周期，以及共享总线的方向切换开销（Turnaround Cycles）；
2. **三维局部热预算（Vertical Thermal Headroom / Power Envelope）**；
3. **存储层到计算层的垂直返回带宽（Memory-to-Core Vertical Return Bandwidth）**：在存算堆叠中，读数据返回是延迟最敏感、体量也最大的垂直流量。

### 1. 垂直电梯通道的批处理与关键度感知调度（Criticality- & Batch-Aware Elevator Scheduling）

当多层共享垂直动态总线（dTDMA Pillar）或稀疏 TSV 柱时，简单的轮询仲裁（Round-Robin）存在两大缺陷：
* **总线方向切换气泡（Bus Turnaround Overhead）**：在共享垂直三态总线或双向复用 TSV 中，当驱动源从 Layer 0 切换至 Layer 2 时，为防止多驱动冲突（Bus Contention）并等待三态驱动器进入高阻态，必须插入 $t_{\text{ta}} = 1\sim 2$ 个周期的死区时间（Dead Cycle / Turnaround Bubble）。若每连续发送 $K$ 个 Flit 切换一次发送层，有效利用率为 $\eta = K / (K + t_{\text{ta}})$。按 Round-Robin 每传输 1 个 Flit 就切换一次（$K = 1$）时，$\eta$ 仅为 $33\%\sim 50\%$。
* **关键路径无差别对待（Criticality Blindness）**：在 3D 存算堆叠（Logic-on-Memory）中，垂直通道同时承载着对延迟极度敏感的**读缺失请求与关键字优先（Critical Word First, CWF）返回数据**，以及对延迟不敏感但体量庞大的**脏缓存行写回（Dirty Writeback）与预取流（Prefetch Stream）**。

因此，3D 垂直资源调度器可以采用**“层粒度量子批处理 + 关键度抢占（Quantum-Batching with Criticality Pre-emption）”**机制：
1. **同层突发聚合（Tier-Level Burst Batching）**：一旦某一层获得垂直总线控制权，调度器允许该层连续发送最多 $K$ 个待传微片（或直到该层垂直发送队列排空），将切换气泡分摊到多个 Flit 上。由 $\eta = K/(K + t_{\text{ta}})$ 可知，要达到 $\eta \ge 85\%$，需要 $K \ge 6$（$t_{\text{ta}} = 1$）或 $K \ge 12$（$t_{\text{ta}} = 2$）。代价是其他层的最坏等待时间约增至 $(N_z - 1)(K + t_{\text{ta}})$ 个周期，因此 $K$ 不能无限增大，这正是需要下一条关键度抢占的原因。
2. **非对称读写与指令停顿松弛度（Slack-Aware）抢占**：利用处理器核 ROB（Reorder Buffer）的停顿状态或内存访问的关键度标签（Criticality Tag），为导致流水线停顿的 L1/L2 Load Miss 及其返回数据赋予最高垂直优先级（High-Priority Elevator Slot），允许其打断后台写回流量的批处理窗口，优先穿越 Z 轴。
3. **防饥饿的优先级升级（Age / Distance Weighting）**：在逐跳垂直链路的网络中，跨越 $\Delta Z$ 层的流量需要在每一层都赢得仲裁，失败的概率与等待时间逐层累积；以年龄（或已等待时间）加权的仲裁可以防止其被局部流量持续压制。在 3D 无缓冲混合网络中，这一机制尤为重要：对在跨层微缓冲中等待过久的微片，应逐级提升其注入优先级（可借鉴 CHIPPER 的 Golden Packet 与 MinBD 的 Silver Flit），以保证它们不会被在网流量无限期饿死，这是混合流控满足活锁/饥饿自由的必要条件。

### 2. 热预算驱动的动态资源节流（Thermal-Budget Scheduling）

当 3D 芯片局部垂直热柱温度逼近阈值 $T_{\text{threshold}}$（如 $85^\circ\text{C}\sim 95^\circ\text{C}$）时，传统的反应式动态热管理（Reactive DTM，如直接门控过热路由器的时钟）会引发**网络分割（Network Partitioning）与拥塞级联扩散**：被关断路由器周围的在途微片会卡在相邻节点的输入缓冲区中，并通过反压（Backpressure）形成向外蔓延的拥塞树；若路由算法无法绕开被关断节点（如确定性维序路由），途经该节点的数据包将被无限期阻塞。

面向 3D NoC 的主动式热预算调度（Proactive Thermal-Budget Scheduling）可以组织为**“配额—排空—降级”的闭环**：
* **垂直热预算配额（Vertical Thermal Token Allocation）**：将每个垂直柱在单位时间窗口（如 $100\ \mu\text{s}$）内允许的最大翻转次数建模为“热令牌（Thermal Tokens）”。靠近散热器的层分配充裕令牌，散热最差的远端层与中间层分配受限令牌。
* **缓冲排空（Buffer Draining）**：当某层路由器的热令牌耗尽时，不直接关断整个路由器，而是**先停止接收新数据包（仅拒绝新的 Header Flit，允许已在途的 Body/Tail Flit 继续排空通过）**，避免虫孔（Wormhole）数据包被截断在半途。这一步要求路由函数在该节点不可用时仍有替代路径，否则等同于反应式关断。
* **渐进式占空比降级（Fine-Grained Duty-Cycling）**：排空之后，将垂直通道的工作模式从全速连续传输降级为 $1:2$ 或 $1:4$ 占空比（Duty-Cycled Mode），在保持连通性的前提下平滑降低局部热流密度。

---

## 六、 前瞻洞察：从“随机包交换”走向“面向大模型的三维时空确定性调度”

站在 2026 年审视，在固定 3D-Mesh 上对路由算法做局部改良，边际收益已经递减。笔者认为，一个值得投入的方向是**面向大模型的三维时空确定性调度（Spatiotemporal Software-Defined 3D NoC）**。

在 3D 堆叠 AI 加速器（如 HBM/SRAM 堆叠 + NPU 阵列）中，通信模式不再是传统多核 CPU 那种难以预测的 Cache 一致性离散小包，而是高度确定、周期性很强的张量数据流与集合通信（All-Reduce, All-Gather, Halo Exchange）。在已知计算图（Computation Graph）的前提下，运行时的路由仲裁与虚通道缓冲在很大程度上是冗余的。在 2D 中，Groq 的 TSP（ISCA 2020）已经证明了由编译器静态编排片上数据移动的可行性。**由编译器联合求解“三维算子映射 + 垂直通道时隙分配 + 无冲突的无缓冲波形路由（Conflict-Free Scheduled Wavefront Routing）”**，让微片像脉动阵列（Systolic Array）一样踩着预设的垂直时隙穿越三维空间，是突破 3D 面积墙与功耗墙的一条重要路径。它的边界同样清楚：MoE 的专家路由、稀疏注意力等数据相关的通信模式无法在编译期完全确定，因此更现实的形态是“静态调度主干 + 动态网络兜底”的混合结构。如何划分两者的边界，本身就是一个研究问题。

---

## 七、 结语

3D NoC 的研究本质，是一场**在固体物理、热力学与制造工艺划定的刚性边界内，重构片上通信微架构的博弈**。脱离了 TSV 节距与 KOZ 面积税去谈 3D-Mesh 的高吞吐，或者脱离了垂直通道稀缺性与跨层乒乓代价去谈纯 3D 无缓冲偏转，结论都只停留在纸面上。唯有把握**“垂直距离极短但接口稀缺、水平布线充裕但单跳距离长、热阻沿 Z 轴非对称累积”**这一核心物理图景，通过**稀疏/总线化混合拓扑、电梯优先与热偏置路由、水平无缓冲、垂直受保护的混合流控、以及关键度与热预算协同调度**的跨层联合设计（Cross-Layer Co-Design），才能真正释放三维集成电路的算力潜能。

---

## 参考文献

1. F. Li, C. Nicopoulos, T. Richardson, Y. Xie, V. Narayanan, M. Kandemir. *Design and Management of 3D Chip Multiprocessors Using Network-in-Memory.* ISCA 2006.（dTDMA 垂直总线）
2. D. Park, S. Eachempati, R. Das, A. K. Mishra, Y. Xie, N. Vijaykrishnan, C. R. Das. *MIRA: A Multi-layered On-Chip Interconnect Router Architecture.* ISCA 2008.
3. T. Moscibroda, O. Mutlu. *A Case for Bufferless Routing in On-Chip Networks.* ISCA 2009.（BLESS）
4. C. Fallin, C. Craik, O. Mutlu. *CHIPPER: A Low-Complexity Bufferless Deflection Router.* HPCA 2011.
5. C. Fallin, G. Nazario, X. Yu, K. Chang, R. Ausavarungnirun, O. Mutlu. *MinBD: Minimally-Buffered Deflection Routing for Energy-Efficient Interconnect.* NOCS 2012.
6. R. Ausavarungnirun, C. Fallin, X. Yu, K. Chang, G. Nazario, R. Das, G. H. Loh, O. Mutlu. *Design and Evaluation of Hierarchical Rings with Deflection Routing.* SBAC-PAD 2014.（HiRD）
7. F. Dubois, A. Sheibanyrad, F. Pétrot, M. Bahmani. *Elevator-First: A Deadlock-Free Distributed Routing Algorithm for Vertically Partially Connected 3D-NoCs.* IEEE Transactions on Computers, 2013.
8. J. Lee, K. Choi. *A Deadlock-Free Routing Algorithm Requiring No Virtual Channel on 3D-NoCs with Partial Vertical Connections.* NOCS 2013.
9. C.-H. Chao, K.-Y. Jheng, H.-Y. Wang, J.-C. Wu, A.-Y. Wu. *Traffic- and Thermal-Aware Run-Time Thermal Management Scheme for 3D NoC Systems.* NOCS 2010.
10. D. Abts et al. *Think Fast: A Tensor Streaming Processor (TSP) for Accelerating Deep Learning Workloads.* ISCA 2020.
11. W. J. Dally, B. Towles. *Principles and Practices of Interconnection Networks.* Morgan Kaufmann, 2004.
