# 第一批 ESL 外部激励

## 范围

这些用例直接构造导入源码中的 `TMultiRing`，通过 `connectDevice()` 连接外部 CHI 端口。转发、路由、NI 队列、仲裁、credit 计算和本地流控均运行原 `src/` 实现。外部文件负责替代缺失的环境依赖、驱动时钟和检查输出，不改导入的 35 个基线文件。

配套 CHI/SoC 调度源码缺失，因此外部适配器的阶段顺序和有限容量端口属于明确的测试假设。所有结果是该测试环境下的功能与相对行为结果；其周期数不能作为已校准的完整 ESL 或 DV 硬件性能。

## 配置输入

`fixtures/topology.csv.in` 使用原拓扑语法。运行时只把 `@PORT_CONFIG@` 替换成 `ports.toml` 绝对路径，写到结果目录的 `effective_topology.csv`。原 CSV 解析器不支持带空格的配置路径，本测试对此显式报错。

| 设定 | 测试值 |
|---|---|
| 拓扑 | 单 die、1 个 FullRing、4 个 CS，顺序 0、1、2、3 |
| 外部端口 | NORMAL，原始 ID 16、17、18、19，各接对应 CS 的 UP |
| 通道 | REQ/RSP/SNP/DAT 各 1 条子通道；业务激励仅 REQ |
| NI 输入/输出 | 单 split 队列深度 4、head 深度 1、输出深度 4 |
| 时序 | 环链路 1 周期、NI 输入/输出各 1 周期、内部 credit ready 2 周期 |
| NI→Bridge | 1 槽；外部接收端 4 槽、每周期最多返回 1 credit |
| 本地 FC on | 仅 REQ；4 个 UP NI 开启；window 16、timeout 32、spread 4、rate 8/128、token cap 4；level 1/2/4/8 |

上述数字仅属于 fixture；没有写入 DV baseline。`base` 与 `flow_on` 的通用配置完全相同，唯一差别是后者的 REQ 通道配置追加 `flowCtrl_En 1`。

## 初始化模式

默认 `--initialization raw` 完全保留原对象的初始化行为。原 `m_injectFailByFc` 在构造时未赋值，关闭 FC 的拥塞路径会读取该 bool；raw 模式用于保留和复现此问题。

`--initialization explicit` 在连接完设备、第一次 tick 之前，**仅**由外部 harness 将 16 个 NI 的 `m_injectFailByFc` 设置为 `false`。该字段用于记录本周期是否因 FC 失败，开启 FC 时原 `xferFc()` 本来就会清零。此模式不修改源文件，但属于明确记录的初始条件补充，不得与 raw 模式混用或称作未经补充的完整原环境。每个 `result.json` 写入初始化模式及字段、值、数量、时点。

## 用例

| 用例 | 输入 CSV 与接收策略 | 验收条件 |
|---|---|---|
| S0 | 不发业务包，运行 32 周期 | 所有网络和 CS 的周期同步，业务队列保持空 |
| S1 | CS0→CS1 一包、CS0→CS3 一包 | 两包正确到达，原计数器显示 CC/CW 两方向均注入过 |
| S2 | CS0→CS2，64 个 REQ，逐周期 offer | 64 包均完成，ID/地址/源目的保持正确 |
| S3 | CS0→CS2，128 个 REQ；48≤cycle<176 停止接收端返还 credit | 源端确实被阻塞；144≤cycle<176 无新接受；恢复后继续接收并排空 |
| S4 | CS0、CS2 各发 128 包到 CS1 | 两源在本次 6000 周期预算内各完成 128 包；不证明任意负载下公平性 |
| S5_off / S5_on | 同一份 S5.csv：CS0、CS3 各发 128 包到 CS2；CS2 每 4 周期消费一包 | 分别验证包守恒、排空；on 必须实际收到非零 FC 消息且出现 token-bucket 阻塞，off 两项必须为 0；记录延迟但不预设改善方向 |

offer 表示“计划发出”；accepted 表示端口有真实 credit 并接受发送。源端受阻时保留当前包，不丢弃、不绕过 credit。

## 每个周期的顺序

1. 全局时间增加恰好 1 周期，外部端点读取上次 commit 的数据和 credit。
2. 端点按接收策略消费、返还 credit，并尝试有 credit 的 REQ 发送。
3. 调用原 `TRing::work()`，再调用原 `TRing::xfer()`。原 TRing 已调度其 Bridge，外部不重复调用 Bridge。
4. 一次 `CHIPort::commit_all()` 公开本周期端口写入；检查端口容量和 credit 保留数。
5. 只读扫描原 NI/head/输出、Highway、Bridge 和外部端口存储，核对实际在途 ID。

每周期独立核对 `accepted = delivered + 实际在途数`，并逐 ID 核对集合。检查在实际队列中的重复 ID/重复拥有的指针、错误目的、数据地址变化、队列/credit 上界和时钟同步。原算法的断言保持启用。FC 阻塞观察在 work 后、xfer 清标志前进行；第 1 周期不读取原构造未初始化的观察标志，从第 2 周期开始读取，业务从第 32 周期开始。每包最多等待 4096 周期，全用例最多 6000 周期；最后还需要连续 32 周期业务全部排空。

单 split fixture 还逐周期核对：`split credit + split 队列占用 + 等待返回的 credit = split 深度`，以及原占用统计等于实际 split/head 占用。Bridge 逐周期核对：原 `credits_sent` 等于适配端口保留数，等于源端可用 credit 加 Bridge 端口已提交的数据，并且不超过真实 NI 可用 credit。独立 head 槽不占 split credit。

`getInputBufferMaxFlitNum()` 在原代码中返回当前占用的最大值，**不是容量**。适配端口的初始接收额度取真实 NI 初始 `getCreditNum()`，检查上界使用本 fixture 的 `splitBufferDepth`。

## 输出及指标定义

- `result.json`：通过/失败、接受/交付/剩余、周期、注入方向、背压和 FC 活动。
- `events.csv`：每个包的 accepted/delivered 事件、计划周期、实际接受周期和交付延迟。
- `cycles.csv`：每周期真实在途数、累计源端无 credit 次数、原 NI 注入失败计数与队列最高占用。
- `stimulus.csv`、`effective_topology.csv`：本次实际使用的激励和拓扑。

`mean_transport_latency_cycles` 从 accepted 到外部接收端消费，含端口适配延迟及接收端 service 等待。`mean_offer_to_delivery_cycles` 从计划 offer 到消费，额外包含源端等待；二者均有最大值。端口的 4 槽容量、数据和 credit 各 1 周期可见延迟写入结果。`source_credit_block_cycles` 按源端逐周期累加；多源同周期可计多次。`ni_injection_failures` 来自原 Highway 的输入失败计数，不与源端阻塞混为一谈。`max_ni_input_occupancy` 包含 split 和 head，因此可能超过 split 深度 4；每个独立队列仍分别检查容量。

## S5 触发条件

原试验的 sink 总吞吐为 1/4 包/周期，每源长期约 1/8；初始 rate 32/128 及试探的 16/128 均未耗尽 token，因此强断言正确报告“未覆盖阻塞”。当前共同 fixture 将 rate 设为 8/128，保持 on/off 的拓扑、激励、接收策略和其余参数一致，仅开关不同。该激励有意触发流控阻塞；不以延迟变好作为通过条件。上述速率试探属于迁入前的历史诊断，原诊断目录未随本分支迁入。当前 8/128 配置的实际复跑见[验证记录](../../docs/ch/tryrun-results.md)。

## 未覆盖

本批不验证 CHI opcode/一致性语义、RSP/SNP/DAT 业务、多播/DMT、多 die/多环、特殊设备/绕行、全局 FCU、功耗或真实 CPU/缓存/SRAM service。REQ 中 opcode 仅为不参与路由的元数据。扩展前需要相应原依赖、配置及额外独立参考检查。
