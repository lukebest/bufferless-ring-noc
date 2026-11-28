# 13 Ring NI 流控机制（外部实现方案）

> 适用硬件：`export_dv200_12top_2bot`（chip_version 1982，12 top die + 2 bottom die）。
> 依据：`esl/MODEL/Ring` 当前实现、12top `ring_cfg` 配置、`SoC_MP_1982` 的 `FlowControlUnit`。
> 关联文档：`03_ring_noc.md`（Ring/NoC 总体）、`01_system_config.md`（数值基线）、`10_verification.md`（验收口径）。

## 1. 结论先行

### 1.1 机制定位

Ring NI 流控是一个**逐 NI、逐方向（CC/CW）的令牌桶速率限制器**，不是链路 credit：

| 机制 | 作用对象 | 解决的问题 |
| --- | --- | --- |
| 链路 credit（`NetworkFlit`/`credit_type`） | 每个 NI 的输入/输出 buffer | 下游 buffer 是否有空位，保证不丢 flit |
| **NI 流控（本文）** | 每个 NI 的注入行为 | 环上拥塞时降低注入速率，避免拥塞扩散和排队恶化 |

NI 流控的核心闭环：

```
注入尝试/成功/失败统计
        │
        ▼
窗口平均（时间维汇聚）
        │
        ▼
本 NI 流控等级 ──► 封装成 NetworkFlowCtrl 消息，沿环反向传播
        │                              │
        │                              ▼
        │                    其他 CS 的 NI 接收表（空间维汇聚，取 max）
        │                              │
        ▼                              ▼
本地拥塞等级 + 远端拥塞等级 + merge 拥塞等级
        │
        ▼
查 flowCtrlLevelTable 得到奖惩等级
        │
        ▼
调节 credit rate（令牌生成速率）
        │
        ▼
令牌桶 → 注入门控（token < 1 时禁止注入）
```

六步与章节对应：

| 步骤 | 章节 | 核心输出 |
| --- | --- | --- |
| 1. 信息统计 | §4 | 每 NI、每方向的 attempt/succ/fail 计数与窗口样本 |
| 2. 信息汇聚 | §5 | 滑动窗口平均、接收表 max、merge 表 max、可选全局 FCU |
| 3. 获得流控等级 | §6 | `send_fc`、`own_fc`、`rcv_fc`、`rcv_merge`、`calc_fc`、`fc_level` |
| 4. 流控信息传递 | §7 | `NetworkFlowCtrl` 反向环传播、接收表更新 |
| 5. 调节流控率 | §8 | `credit_rate[d]` 奖惩与总速率钳位 |
| 6. 令牌生成 | §9 | 令牌补充、注入门控、成功消费 |

### 1.2 12top 默认状态：机制存在但关闭

这是外部实现最重要的前提：

| die / 通道 | 流控配置 | 实际状态 | 依据 |
| --- | --- | --- | --- |
| top die，REQ 通道 | `Network_parameter{0,1}.csv_Req` 有完整 `flowCtrl*` 参数，但 `flowCtrl_En false` | **关闭** | `parameter_AI_top/ring_cfg/Network_parameter0.csv_Req:29` |
| top die，RSP/SNP/DAT 通道 | 无 `flowCtrl*` 参数（或仅无 `flowCtrl_En`） | **关闭** | 各 `Network_parameter*.csv_{Rsp,Snp,Dat}` |
| bottom die，全部通道 | `Network_parameter_common.csv` 仅 4 行，无 `flowCtrl*`；REQ/SNP 通道文件也无 | **关闭** | `parameter_AI_bottom/ring_cfg/Network_parameter_common.csv` |
| 全局 FlowControlUnit | `global_flow_control_en/ring_en/ha_en false` | **关闭** | `soc_md.cfg:23-27` |

因此：

- 12top af01 基线中 **没有 NI 流控消息、没有令牌门控、没有 credit rate 调整**；`log/RingLog/*_FlowCtrl.csv` 只有表头属于正常现象。
- 外部实现必须先实现“关闭即完全旁路”的行为，保证与基线逐周期/逐 flit 对齐；流控状态机作为可配置选项实现。参考模型在关闭时仍会累计注入统计计数器/标志，但不进入采样、消息生成、速率调节和令牌门控，因此对注入行为没有影响。
- 若要在外部模型中启用，必须同时把对应 ring 的 `flowCtrl_En` 置 true（见 §10.5），不能只改 `flowCtrl_For_ALLCS`。

### 1.3 不在本文范围

- 链路 credit、输入/输出 buffer 深度、RBRG slot、leaf-tag/i-tag、L1/L2 swap 的完整语义（见 `03_ring_noc.md`）。
- `fc_config.csv` 描述的旧 Inject/Eject 反压 + `fc_flit` 方案（当前代码未实现，见 §12）。
- SMMU/HA 的全局 cbusy 业务逻辑；本文只说明 Ring 如何向全局 `FlowControlUnit` 汇聚（见 §11）。

---

## 2. 术语、实体与总体时序

### 2.1 术语

| 名称 | 含义 |
| --- | --- |
| ring / network | 一个 die 内的一条物理环；每个通道（REQ/RSP/SNP/DAT）及子通道独立建模 |
| CS | Cross Station，环上节点；top die 每个 ring 21 个 CS |
| NI | Network Interface，CS 与设备/RBRG 之间的接口；每个 CS 最多两个 NI 槽位 |
| NI 本地端口 `p` | `UP=0`、`DOWN=1`；决定使用哪一组 `up*/down*` 流控配置 |
| 环方向 `d` | `CC=0`、`CW=1`；流控统计、令牌桶、消息传播都按 `d` 分开 |
| 注入 | 设备 flit 从 NI 进入 ring highway |
| 弹出 | flit 从 ring highway 进入目的 NI 的 output buffer |
| 物理失败 | 非流控原因导致的注入失败（highway 忙、仲裁未选中等） |
| FC 失败 | 因令牌不足被流控门控的注入失败 |
| merge 拥塞 | CS 向本地 NI 弹出失败（output buffer 满、swap 阻塞等）的统计 |

### 2.2 实体粒度

一个流控运行时实例对应：

```
(ring_id, channel, sub_channel, cs_id, ni_port)
```

其中 `ni_port ∈ {UP, DOWN}`。每个实例内部再按 `d ∈ {CC, CW}` 维护两套统计、等级、令牌桶。

12top 若启用 top REQ 通道：

- 每颗 top die 有 36 个设备 NI（20 AIC + 16 COC，`manyring.csv` ConnectDev 计数）；
- 每个 NI 对应一个流控实例，因此 **36 个实例/die**（REQ 子通道 0）；
- 若未来 RSP/SNP/DAT 也配置 `flowCtrl_En`，按对应通道/子通道的 NI 数量扩展。

注意：21 CS/ring × 2 ring 是 CS 槽位数，不是 NI 数；并非每个 CS 都挂两个 NI。设备 NI（AIC/COC/HA/3DIO/SLLC 等）与 RBRG NI 共用同一套 `TNetworkInterfaceBase` 流控状态机，实例应按实际创建的 NI 计数。

### 2.3 每周期执行顺序（必须对齐）

参考模型的一个周期分为 work 与 xfer 两个阶段，顺序直接影响流控反应延迟：

| 顺序 | 阶段 | 流控相关动作 |
| --- | --- | --- |
| 1 | CS `work_phase`：数据仲裁 | 候选 flit 检查令牌；成功注入时扣令牌；设置 attempt/success/fail 标志 |
| 2 | CS `work_phase`：FC 仲裁 | 从 NI 的发消息列表取 FC 消息；把到达本 CS 的 FC 消息复制给本地 NI |
| 3 | CS `work_phase`：统计更新 | `updateInjectFailCnt` 把本周期的 attempt/success/fail 累加到 NI 计数器 |
| 4 | NI `work` | `workFc`：窗口采样、接收汇聚、生成本地发送等级、超时评估、调节 credit rate、补充令牌 |
| 5 | CS `xfer_phase` | 数据 flit 与 FC 消息一起发往邻居 CS |
| 6 | NI `xfer` | `xferFc`：把本周期收到的 FC 副本写入接收表，清除本周期标志 |

关键推论：

- 数据仲裁在令牌补充之前，因此本周期新生成的令牌从**下一周期**开始可用。
- FC 消息在本周期 NI `work` 生成，最早在**下一周期**被 CS FC 仲裁取走并发出。
- 收到的 FC 副本在本周期末写入接收表，最早在**下一周期** NI `work` 被汇聚。
- 等级/速率在超时周期 `N` 更新，令牌补充在 `N` 末使用新速率，首次影响注入在 `N+1`。

外部实现若采用事件驱动或固定周期循环，应保持上述 1→6 的顺序；这是逐周期对齐的必要条件。

---

## 3. 对象模型与状态

### 3.1 每个 NI 流控实例的状态

| 状态 | 类型 | 初值 | 说明 |
| --- | --- | --- | --- |
| `fc_en` | bool | 配置 | 本 NI 是否启用流控 |
| `merge_en` | bool | 配置 | 是否启用 merge 流控消息 |
| `cnt_window` | uint32 | 配置（64） | 统计窗口/超时周期 |
| `timeout_line` | uint32 | 配置（128） | 只用于计算滑动窗口样本容量 |
| `table_up_mask` / `table_down_mask` | uint64 | 配置（全 1） | 接收汇聚时允许的源 CS 位图 |
| `merge_table_up_mask` / `merge_table_down_mask` | uint64 | 配置（全 1） | merge 汇聚掩码 |
| `shared_bucket` | bool | 配置（true） | CC/CW 是否共用一个令牌桶 |
| `token_cap` | double | 配置（8.0） | 令牌桶上限 |
| `attempt_cnt[d]` | uint64 | 0 | 注入尝试次数（有合格候选即计一次） |
| `succ_cnt[d]` | uint64 | 0 | 实际注入成功次数 |
| `fail_all_cnt[d]` | uint64 | 0 | 有候选但本周期未注入成功 |
| `fail_no_fc_cnt[d]` | uint64 | 0 | 上述失败中排除 FC 门控原因 |
| `*_old[d]` | uint64 | 0 | 上一次窗口采样时的计数器快照 |
| `sample_*[d]` | 环形 buffer\<uint32\> | 空 | 每窗口增量样本，容量 `max(1, timeout_line/cnt_window)` |
| `avg_*[d]` | uint32 | 0 | 样本的**整数平均**（向下取整） |
| `merge_fail_cnt` / `merge_fail_old` | uint64 | 0 | 本地 NI 弹出失败计数及其快照 |
| `sample_merge` | 环形 buffer\<uint32\> | 空 | merge 失败窗口增量 |
| `avg_merge` | uint32 | 0 | merge 失败的整数平均 |
| `send_fc[d]` | uint32 | 0 | 最近一次广播出去的等级（0..7） |
| `own_fc[d]` | uint32 | 0 | 本地失败等级（用于计算综合等级） |
| `own_succ[d]` | uint32 | 0 | 本地成功等级（参考模型计算但不参与公式，见 §15） |
| `send_msg[d]` | NetworkFlowCtrl* | null | 待在方向 `d` 发出的 FC 消息 |
| `send_merge_msg[d]` | NetworkFlowCtrl* | null | 待发的 merge FC 消息 |
| `out_msg_buf[d]` | list | 空 | 本 CS 交付给本 NI 的 FC 副本（按传播方向） |
| `out_merge_msg_buf` | list | 空 | 交付给本 NI 的 merge FC 副本 |
| `fc_table[d][p][cs]` | uint32 | 0 | 接收表：传播方向 `d`、源 NI 端口 `p`、源 CS `cs` |
| `merge_table[p][cs]` | uint32 | 0 | merge 接收表（不区分传播方向） |
| `rcv_fc[d]` | uint32 | 0 | 汇聚后的远端等级（控制注入方向 `d`） |
| `rcv_merge` | uint32 | 0 | 汇聚后的 merge 等级（0..7） |
| `calc_fc[d]` | int | 0 | 综合拥塞指数（0..14） |
| `timeout_cnt[d]` | uint32 | 0 | 超时计数器 |
| `timeout[d]` | bool | false | 本周期是否为超时评估周期 |
| `slide` | uint32 | 0 | 窗口采样相位 |
| `credit_rate[d]` | double | 1.0 | 每周期令牌生成速率 |
| `token[d]` | double | `token_cap` | 当前令牌数 |
| `steady` | bool | `steady_en` | 稳态旁路标志（true 时门控/扣令牌均跳过） |
| `last_calc[d]` / `calc_total[d]` | uint32 | 0 | 仅用于性能统计 |

### 3.2 每个 ring 的 FC 消息通道状态

每个 `(ring, channel, sub_channel)` 需要在每个 CS、每个方向维护：

| 状态 | 说明 |
| --- | --- |
| `highway_fc_buf[d]` | 从邻居收到的 FC 消息 FIFO，容量参考模型为 `inLatency*2 + 1` |
| `send_fc_slot[d]` | 本周期准备发往方向 `d` 的 FC 消息（最多 1 条） |
| `send_merge_slot[d]` | 本周期准备发往方向 `d` 的 merge FC 消息（最多 1 条） |
| `spread_cnt` | 消息剩余可传播的 CS 跳数，初值 `flowCtrlSpreadCnt` |

FC 消息使用**独立于数据 flit 的旁路 slot**：同一周期同一方向可以同时发送一个数据 flit 和一条 FC 消息。

### 3.3 数据仲裁需要的注入上下文

| 状态 | 说明 |
| --- | --- |
| `candidate[d]` | 本周期该方向可注入的候选 flit（来自 input head） |
| `buffer_dir` | 候选 flit 实际来自 CC 还是 CW 输入 buffer |
| `attempt_flag[d]` | 候选存在且 NI 仍允许继续注入（`isIntoWay`） |
| `success_num[d]` | 本周期实际注入到方向 `d` 的 flit 数（0/1） |
| `fail_by_fc` | 本周期候选因令牌不足被门控 |
| `fail_all_flag[d]` | 候选存在但 `success_num[d]==0` |
| `fail_no_fc_flag[d]` | `fail_all_flag[d]` 且不是 FC 门控导致 |

---

## 4. 步骤一：信息统计

### 4.1 统计对象

每个 NI、每个环方向 `d` 统计四类事件：

| 计数器 | 触发条件 | 物理含义 |
| --- | --- | --- |
| `attempt` | 本周期存在候选 flit，且 NI 未被 `maxSplitNum` 限制 | 有一次注入机会 |
| `succ` | 候选 flit 实际进入 highway | 注入成功 |
| `fail_all` | 有候选、但本周期注入成功数为 0 | 注入失败（含 FC 门控与物理失败） |
| `fail_no_fc` | `fail_all` 且不是 FC 门控导致 | 排除流控后的“物理失败” |

`fail_no_fc` 的作用是避免正反馈：流控自己造成的失败不应再次抬高流控等级。

### 4.2 事件产生位置

在 CS 的数据仲裁中：

1. 找到方向 `d` 的候选 flit 后，置 `attempt_flag[d]=true`。
2. 若令牌不足且不处于 swap/steady，置 `fail_by_fc=true`，本周期不再尝试发送。
3. 若成功调用 `popCandidate`，`success_num[d]++`，并扣令牌。
4. 本周期结束时：
   - `fail_all_flag[d] = (success_num[d]==0 && candidate[d] 存在)`
   - `fail_no_fc_flag[d] = fail_all_flag[d] && !fail_by_fc`

然后在 CS 的 work 阶段末尾、NI 的 `workFc` 之前，把本周期标志累加到计数器：

```
for d in {CC, CW}:
    if attempt_flag[d]:      attempt_cnt[d] += 1
    if fail_no_fc_flag[d]:   fail_no_fc_cnt[d] += 1
    if fail_all_flag[d]:     fail_all_cnt[d] += 1
    succ_cnt[d] += success_num[d]
```

计数器的复位（`attempt_flag`、`fail_*_flag`、`fail_by_fc`）发生在**本周期末的 NI xfer**，因此每个标志恰好代表一个周期。

> 参考模型细节：`attempt_flag` 只在候选存在且 `isIntoWay()` 为真时设置；如果 NI 本周期已经注入了 `maxSplitNum` 个 flit，后续候选不会计为 attempt。
> `success_num` 在 NI 的 `work` 开始时清零；由于 CS 数据仲裁先于 NI `work`，清零不会丢失本周期成功数。

### 4.3 窗口采样

统计不是每周期都参与流控，而是按 `cnt_window` 采样：

```
if slide >= cnt_window:
    slide = 0
    for d in {CC, CW}:
        push_sample(sample_attempt[d],  delta(attempt_cnt[d],      attempt_old[d]))
        push_sample(sample_succ[d],     delta(succ_cnt[d],         succ_old[d]))
        push_sample(sample_fail_all[d], delta(fail_all_cnt[d],     fail_all_old[d]))
        push_sample(sample_fail_no_fc[d], delta(fail_no_fc_cnt[d], fail_no_fc_old[d]))
        update all *_old[d] = current
    merge_fail = output_fail_cnt[ni_port][CC] + output_fail_cnt[ni_port][CW]
    push_sample(sample_merge, delta(merge_fail, merge_fail_old))
    merge_fail_old = merge_fail
else:
    slide += 1
```

要点：

- **采样相位与超时相位不同**：采样检查发生在自增之前，超时检查发生在自增之后。12top（window=64）下：
  - 超时周期：第 64、128、192… 拍；
  - 采样周期：第 65、130、195… 拍；
  - 首个样本包含第 1..65 拍的计数。
- 样本容量 `N = max(1, timeout_line / cnt_window)`，12top 为 `128/64 = 2`。即平均最多使用最近 2 个样本。
- 样本以 `uint32` 存储；差值由 `uint64` 计数器相减后截断。正常仿真不会溢出。
- 平均数是**整数向下取整**，例如两个样本 8、9 → `(8+9)/2 = 8`，不是 8.5。
- `window=0` 会导致除零，外部实现应校验 `cnt_window > 0`。

### 4.4 平均计算

每周期（不止超时周期）重算：

```
for d:
    avg_attempt[d]     = mean_floor(sample_attempt[d])
    avg_succ[d]        = mean_floor(sample_succ[d])
    avg_fail_all[d]    = mean_floor(sample_fail_all[d])
    avg_fail_no_fc[d]  = mean_floor(sample_fail_no_fc[d])
avg_merge = mean_floor(sample_merge)
```

空 buffer 的平均值为 0。

随后按配置选择用于发送等级的失败平均：

```
fail_avg[d] =
    use_no_fc_fail_rate ? avg_fail_no_fc[d] : avg_fail_all[d]

own_fail_avg[d] =
    own_use_total_fail_rate ? avg_fail_all[d] : fail_avg[d]
```

12top REQ 通道：

- `flowCtrlUseNoFlowctlFailRate true` → 发送等级使用 `avg_fail_no_fc`；
- `flowCtrlOwnUseTotalFailRate false` → 本地等级也使用 `fail_avg`（即 `avg_fail_no_fc`）。

### 4.5 merge 失败统计

merge 统计的是**本 CS 向本 NI 弹出 flit 的失败**，不是注入失败：

```
merge_fail = output_fail_cnt[ni_port][CC] + output_fail_cnt[ni_port][CW]
```

`output_fail_cnt` 在以下情况递增（`TCsHighWay` 弹出路径）：

- L1 swap 阻塞；
- 目的 NI output buffer 满 / 无 credit；
- probability reject（若该端口启用）。

因此 merge 消息表达的是“本地 sink 拥塞”，用于让环上其他源端提前降速。

### 4.6 参考实现的统计偏差（需注意）

参考模型在把 `fail_no_fc` 归属到 UP/DOWN NI 时，用的是 `tryLocalToWay` 中 NI 轮询结束后的 `inPort` 对应的 NI 的 `fail_by_fc`，而不是被判定失败的那个 NI：

```cpp
m_linkNi.at(UP_DIRECTION)->m_injectFailNoFlowCtrlFlag[direction] =
    !m_linkNi.at(inPort)->m_injectFailByFc;
```

`inPort` 等于本方向本轮仲裁的起始 NI（`m_localInputTokenList[direction]`），不一定是正在判定失败的 NI。单 NI 的 CS 不受影响；双 NI 的 CS 可能出现归属偏差。

此外，`m_injectFailByFc` 是 **NI 级单 bool**，不是方向级：同一周期一个方向被 FC 门控、另一个方向发生物理失败时，后者也可能被误归类为 FC 失败。这在 `maxSplitNum=2` 且两个方向同周期都有候选时可能发生。

外部实现建议：

- 默认提供 `legacy_fail_attribution = true`，复刻该行为以做逐周期对齐；
- 同时提供 `legacy_fail_attribution = false`，按“谁被门控就记谁”的正确语义实现，用于架构分析和后续修正。

---

## 5. 步骤二：信息汇聚

信息汇聚分三个维度：时间维、空间维、跨环/跨 die 维。

### 5.1 时间维：滑动窗口平均

- 每个 NI、每个方向独立维护样本队列；
- 队列容量 `N = max(1, timeout_line / cnt_window)`；
- 新样本入队时若已满则弹出最旧样本；
- 平均值为当前队列的整数平均。

12top 参数下 `N=2`，因此流控等级对拥塞的响应有 1~2 个窗口的滞后。

### 5.2 空间维：接收表取最大值

每个 NI 维护 `fc_table[travel_dir][src_port][src_cs]`：

- `travel_dir`：FC 消息在环上的传播方向（CC/CW）；
- `src_port`：产生该消息的 CS 的 NI 本地端口（UP/DOWN）；
- `src_cs`：产生该消息的 CS id；
- 值：该源 CS 广播的流控等级（0..7）。

接收汇聚规则：

```
for travel in {CC, CW}:
    new_value = 0
    for src_port in {UP, DOWN}:
        mask = (src_port == UP) ? table_up_mask : table_down_mask
        for src_cs in 0..node_num-1:
            if bit(mask, src_cs) and fc_table[travel][src_port][src_cs] >= new_value:
                new_value = fc_table[travel][src_port][src_cs]
    # 传播方向 travel 的信息用于控制相反方向的注入
    rcv_fc[1 - travel] = new_value
```

关键点：

- 汇聚算子是**取最大值**（最坏源优先），不是平均或求和。
- 方向发生一次反转：在 `travel` 方向传播的拥塞信息，控制注入方向 `1-travel`。原因见 §7.2。
- `mask` 的位下标是**源 CS id**，不是端口号；12top `flowCtrl_For_ALLCS` 生成 `(1<<nodeNum)-1`，即所有源都参与。
- `src_port` 的 UP/DOWN 分别对应 `up/down` 两组掩码，允许外部配置“只信任某些 NI 端口的报告”。
- 表中没有条目或从未收到消息时值为 0。
- **没有老化/超时机制**：表项一直保持最后一次收到的值；源端拥塞解除时会广播 0 来清除。若源端超出传播范围，则远端从未收到过它的非零值。

### 5.3 merge 维：不分传播方向取最大

```
new_value = 0
for src_port in {UP, DOWN}:
    mask = merge_table_up_mask / merge_table_down_mask
    for src_cs in 0..node_num-1:
        if bit(mask, src_cs) and merge_table[src_port][src_cs] >= new_value:
            new_value = merge_table[src_port][src_cs]
rcv_merge = new_value
```

merge 表不区分 `travel_dir`：同一条 merge 消息会在 CC/CW 两个方向各发一份，接收端只保留“源端口 × 源 CS”维度，取所有方向的最大值。

### 5.4 跨环/跨 die 维：全局 FlowControlUnit（可选）

Ring 侧的 NI 流控是**单 ring 内**的闭环。跨 ring/die 的拥塞信息由全局 `FlowControlUnit` 聚合，但它：

- 默认关闭（`global_flow_control_* false`）；
- 不参与 NI 令牌桶；
- 只被 SMMU/HA 等模块读写，用于系统级 outstanding 调节。

若外部实现只对齐 12top 基线，可以完全不实现；若要支持开启，见 §11。

---

## 6. 步骤三：获得流控等级

本步骤产生三类等级：

1. `send_fc[d]`：本 NI 广播给其他 CS 的等级；
2. `own_fc[d]`：本 NI 的本地失败等级（用于综合时扣除自身贡献）；
3. `rcv_fc[d]` / `rcv_merge`：从其他 CS 汇聚来的等级。

最终由 `calc_fc[d]` 查表得到奖惩等级 `fc_level`。

### 6.1 阈值映射（发送等级与本地等级）

配置 `flowCtrlLevel` 是一组升序阈值。12top：

```
flowCtrlLevel 8 16 24 32 40 48 56
```

映射函数：

```
map_level(avg):
    for i = len(levels) down to 1:
        if avg >= levels[i-1]:
            return i          # 1..7
    return 0
```

边界示例：

| avg | 等级 |
| --- | --- |
| 0..7 | 0 |
| 8..15 | 1 |
| 16..23 | 2 |
| 24..31 | 3 |
| 32..39 | 4 |
| 40..47 | 5 |
| 48..55 | 6 |
| ≥56 | 7 |

注意：

- 阈值比较是 `>=`（merge 等级是 `>`，见 §6.4）。
- `avg` 是整数平均，不是失败率；低流量下失败次数少，等级自然低。
- `own_fc` 使用 `own_fail_avg`（12top 与发送等级同源）。
- `own_succ` 用同一套阈值映射 `avg_succ`，但**不参与**当前综合公式（见 §15）。

### 6.2 发送等级的更新与消息生成

非 half-ring（12top top die 属于此类）：

```
for d in {CC, CW}:
    new_level = map_level(fail_avg[d])
    if new_level != send_fc[d]:
        if send_msg[1-d] != null:
            send_msg[1-d].fc_value = new_level      # 原地更新，不重复发
        else:
            send_msg[1-d] = new NetworkFlowCtrl(
                src_cs    = this_cs,
                src_port  = ni_port,
                fc_value  = new_level,
                spread    = flowCtrlSpreadCnt)
    send_fc[d] = new_level
    own_fc[d]  = map_level(own_fail_avg[d])
    own_succ[d]= map_level(avg_succ[d])             # 计算但不使用
```

Half-ring：

```
new_level = map_level(fail_avg[CC])
for d in {CC, CW}:
    if new_level != send_fc[d]:
        send_msg[d] = new NetworkFlowCtrl(...)      # 两个方向各新建一条
    send_fc[d] = new_level
own_fc[CC] = own_fc[CW] = map_level(own_fail_avg[CC])
```

要点：

- 发送方向是 `1-d`：CC 的拥塞信息走 CW，CW 的拥塞信息走 CC。
- 非 half-ring 每个方向最多保留一条待发消息；等级变化时原地改值，避免消息堆积。
- 消息只在等级**变化**时生成/更新；等级稳定时不重复发送。
- 等级变化只可能发生在新的窗口样本入队之后（因为平均只在采样周期变化），所以消息生成节奏是“采样周期 + 1 拍被发出”。

### 6.3 综合拥塞指数

在超时周期：

```
rcv      = shared_bucket ? max(rcv_fc[CC], rcv_fc[CW]) : rcv_fc[d]
own      = shared_bucket ? max(own_fc[CC], own_fc[CW]) : own_fc[d]
calc_fc[d] = clamp(rcv_merge + rcv - own + 7, 0, 14)
```

设计含义：

- `rcv_merge + rcv`：远端/本地 sink 的拥塞压力；
- `- own`：扣除本 NI 自己报告的失败贡献，避免“自己吓自己”的正反馈；
- `+7`：无任何信息时的中性偏置；
- `clamp 0..14`：匹配等级表列数（15 列）。

典型取值：

| `rcv_merge` | `rcv` | `own` | `calc_fc` | 解释 |
| --- | --- | --- | --- | --- |
| 0 | 0 | 0 | 7 | 无信息 |
| 0 | 7 | 0 | 14 | 远端重拥塞，本地无失败 → 最强惩罚候选 |
| 0 | 0 | 7 | 0 | 只有本地失败 → 不惩罚自己 |
| 0 | 7 | 7 | 7 | 本地失败解释了拥塞 → 中性 |
| 7 | 7 | 0 | 14 | merge 重拥塞 + 远端重拥塞 → 最强惩罚候选 |

### 6.4 merge 等级

merge 等级使用独立的阈值 `flowCtrlMergeLevel`，12top 同样为 `8 16 24 32 40 48 56`，但比较是**严格大于**：

```
new_level = 0
for i = len(merge_levels) down to 1:
    if avg_merge > merge_levels[i-1]:
        new_level = i
        break
if new_level != send_merge_value:
    for d in {CC, CW}:
        if send_merge_msg[d] != null:
            send_merge_msg[d].fc_value = new_level
        else:
            send_merge_msg[d] = new NetworkFlowCtrl(... spread=flowCtrlSpreadCnt)
send_merge_value = new_level
```

因此 `avg_merge == 8` 仍是 0 级，`9` 才是 1 级；这点与主等级不同。

### 6.5 等级表 `flowCtrlLevelTable`

表由 `flowCtrlLevelTableRow` 配置，行号 = `rcv_merge`（0..7），列号 = `calc_fc`（0..14），值为 `fc_level`（-3..3）：

| row\col | 0 | 1 | 2 | 3 | 4 | 5 | 6 | 7 | 8 | 9 | 10 | 11 | 12 | 13 | 14 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 0 | -3 | -3 | -3 | -2 | -2 | -1 | -1 | -1 | 1 | 1 | 2 | 2 | 3 | 3 | 3 |
| 1 | 1 | 1 | 1 | 1 | 1 | 1 | 2 | 2 | 2 | 2 | 2 | 2 | 2 | 3 | 3 |
| 2 | 1 | 1 | 1 | 1 | 1 | 2 | 2 | 2 | 2 | 2 | 2 | 2 | 3 | 3 | 3 |
| 3 | 1 | 1 | 1 | 1 | 2 | 2 | 2 | 2 | 2 | 2 | 2 | 3 | 3 | 3 | 3 |
| 4 | 1 | 1 | 1 | 2 | 2 | 2 | 2 | 2 | 2 | 2 | 3 | 3 | 3 | 3 | 3 |
| 5 | 1 | 1 | 2 | 2 | 2 | 2 | 2 | 2 | 2 | 3 | 3 | 3 | 3 | 3 | 3 |
| 6 | 1 | 2 | 2 | 2 | 2 | 2 | 2 | 2 | 3 | 3 | 3 | 3 | 3 | 3 | 3 |
| 7 | 2 | 2 | 2 | 2 | 2 | 2 | 2 | 3 | 3 | 3 | 3 | 3 | 3 | 3 | 3 |

语义：

- `fc_level > 0`：惩罚（降速），值 1/2/3 对应轻/中/重；
- `fc_level == 0`：不调整速率；
- `fc_level < 0`：奖励（提速），值 -1/-2/-3 对应轻/中/重。

行号越大（merge 拥塞越重），同一个 `calc_fc` 越容易得到正惩罚。例如 `calc_fc=0`：

- row 0 → -3（奖励）；
- row 1..6 → +1（惩罚）；
- row 7 → +2（更强惩罚）。

查表边界：

```
fc_level = 0
if rcv_merge < len(table) and calc_fc[d] < len(table[rcv_merge]):
    fc_level = table[rcv_merge][calc_fc[d]]
```

若配置缺失或维度不足，`fc_level` 保持 0，后续只做总速率钳位、不做奖惩。

---

## 7. 步骤四：流控信息传递

### 7.1 消息格式

```cpp
class NetworkFlowCtrl {
    uint32_t m_csId;         // 源 CS id
    uint32_t m_localPort;    // 源 NI 端口：0=UP, 1=DOWN
    uint32_t m_fcValue;      // 等级 0..7
    uint32_t m_fcSpreadCnt;  // 剩余传播跳数
    tick     ready_time;     // 在高速通道上的可用时刻
};
```

FC 消息没有 CHI 载荷，不占用 CHI 通道，也不参与数据 flit 的 credit。

### 7.2 发送方向

非 half-ring：

| 被测方向 `d` | 消息发送方向 | 接收端用途 |
| --- | --- | --- |
| CC | CW | 控制接收端向 CC 注入 |
| CW | CC | 控制接收端向 CW 注入 |

原因：源 CS 在方向 `d` 上观测到注入困难，说明沿 `d` 向前的下游拥塞；把信息沿 `1-d` 反向传播，正好通知那些“如果向 `d` 注入就会朝拥塞点前进”的节点。

half-ring：

- 两个方向都发送，因为其中一个方向可能是端点/死路；
- 等级取 `fail_avg[CC]` 作为两个方向的共同值。

### 7.3 环上传播

FC 消息与数据 flit 共享“每方向每周期一个发送机会”，但使用独立 slot：

1. **取消息**：CS FC 仲裁从本 CS 的每个 NI 的 `send_msg[d]` 取一条，放入 `send_fc_slot[d]`。
2. **设置可用时刻**：`ready_time = current_cycle + out_latency[d]`，`out_latency[d]` 来自 ring `Link` 配置（top die 实际链路 1..3 拍；bottom die 1..10 拍不等）。
3. **发送**：xfer 阶段把 `send_fc_slot[d]` 交给方向 `d` 的邻居 CS，或交给自身（单 CS ring / 端点回环）。
4. **接收缓冲**：邻居的 `highway_fc_buf[d]` 入队；FIFO 容量为 `in_latency*2 + 1`。
5. **本 CS 交付**：在 work 阶段，若队首 `ready_time <= current_cycle`，弹出；对本 CS 的所有本地 NI（UP/DOWN）各复制一份，放入其 `out_msg_buf[d]`：
   - 复制体的 `ready_time = current_cycle + ni_out_latency*2 - 1`；
   - 复制体保留源 `csId`、源 `localPort`、`fcValue`、`spreadCnt`。
6. **递减与丢弃**：
   - 主消息 `spreadCnt--`；
   - 若 `spreadCnt <= 0` 或消息回到源 CS（`csId == current_cs`），停止转发；
   - 否则在同一周期的 xfer 阶段继续发往同方向邻居（不是下一周期）。
7. **NI 入表**：NI 在 xfer 阶段把 `out_msg_buf[d]` 中的所有副本写入 `fc_table[d][src_port][src_cs]`，然后清空。

### 7.4 传播范围

- `flowCtrlSpreadCnt = 8` 表示消息最多经过 8 个 CS 的交付点。
- 主等级消息：环足够大（≥9 CS）时，源 CS 之后的第 1..8 个 CS 都能收到（最后一跳副本的 `spreadCnt=0` 仍会被主表接受，因为主表检查 `>=0` 恒真）。
- merge 消息：接收表只接受 `spreadCnt > 0` 的副本，因此只覆盖第 1..7 个 CS。
- 若环的 CS 数 **不大于** spread（例如 7 或 8 CS、spread 8），消息会在耗尽跳数前绕回源 CS：它会在源 CS **再交付一次给源 NI**，然后被丢弃。12top top ring 为 21 CS、spread 8，不会发生；外部实现若用于小环需要覆盖该分支。

### 7.5 时序公式

设源 CS 在周期 `T` 的 NI work 中生成/更新消息。以下为无 FC 缓冲反压的标称时序（FC 消息很多时可能排队）：

| 事件 | 时刻 |
| --- | --- |
| 消息进入 `send_msg` | `T` 末 |
| CS FC 仲裁取走并发出 | `T+1` work 取走，`T+1` xfer 发出 |
| 第 1 个邻居的 FC 缓冲收到 | `T+1` 末 |
| 第 1 个邻居 work 处理并交付给本地 NI | `T+1+out_latency` |
| 第 1 个邻居的 NI 在接收表看到 | 同一周期末（NI xfer） |
| 第 1 个邻居的 NI 汇聚到 `rcv_fc` | `T+2+out_latency` 的 NI work |
| 第 k 个邻居 work 可见 | `T+1+Σ out_latency(1..k)`（按逐跳链路延迟累加） |
| 速率调整生效 | 下一次超时周期（`cnt_window` 拍粒度） |

注意：复制体上计算的 `ready_time = current + out_latency*2 - 1` 在参考模型的 `updateFlowCtrlTable` 中**没有被检查**；副本在同一个 xfer 阶段直接入表。外部实现若追求逐周期一致，应忽略该 `ready_time`，按“CS work 交付、NI xfer 入表”处理。

### 7.6 接收表更新

```
on NI xfer:
    for fc in out_msg_buf[travel]:
        fc_table[travel][fc.src_port][fc.src_cs] = fc.fc_value
        delete fc
    clear out_msg_buf[travel]
```

- 主表检查 `spreadCnt >= 0`（参考模型写法，等价于始终接受）；
- merge 表检查 `spreadCnt > 0`。

### 7.7 merge 消息通道

merge 消息与主等级消息并行传递，但：

- 生成条件：`merge_en` 为真；
- 源数据：`avg_merge`（本地 NI 弹出失败）；
- 阈值：`flowCtrlMergeLevel`，比较为 `>`；
- 发送方向：CC/CW 两个方向都发；
- 消息格式相同，`fcValue` 为 merge 等级 0..7；
- 接收表：`merge_table[src_port][src_cs]`，不区分传播方向；
- 汇聚：在 UP/DOWN 两个源端口、所有源 CS 上取最大值；
- 用途：作为 `flowCtrlLevelTable` 的行号，并决定使用 egress 还是 ingress 的 credit 水位。

12top 中 merge 与主等级的 `spreadCnt`、窗口、令牌桶参数相同；`flowCtrlMergeRate/Window/TimeoutLine` 在 ring 配置层会被解析，但 CS/NI 层没有把它们用于 merge 评估（merge 沿用主 `cnt_window`/`timeout`），见 §15。

---

## 8. 步骤五：调节流控率

### 8.1 参数

12top top REQ 通道（`Network_parameter_common.csv` + `_Req`）：

| 参数 | 值 | 归一化 | 用途 |
| --- | --- | --- | --- |
| `flowCtrlEgrCreditRateMax` | 128 | 1.0 | merge>0 时总速率上限 |
| `flowCtrlEgrCreditRateMin` | 72 | 0.5625 | merge>0 时总速率下限 |
| `flowCtrlIngCreditRateMax` | 128 | 1.0 | merge==0 时总速率上限 |
| `flowCtrlIngCreditRateMin` | 72 | 0.5625 | merge==0 时总速率下限 |
| `flowCtrlEgrCreditRateHighWater` | 36 | 0.28125 | egress 惩罚分支水位 |
| `flowCtrlEgrCreditRateLowWater` | 36 | 0.28125 | egress 奖励分支水位 |
| `flowCtrlIngCreditRateHighWater` | 36 | 0.28125 | ingress 惩罚分支水位 |
| `flowCtrlIngCreditRateLowWater` | 36 | 0.28125 | ingress 奖励分支水位 |
| `flowCtrlPunishMulL1/L2/L3` | 112/96/64 | 0.875/0.75/0.5 | 惩罚乘法系数 |
| `flowCtrlPunishSubL1/L2/L3` | -2/-4/-8 | -0.015625/-0.03125/-0.0625 | 惩罚加法系数 |
| `flowCtrlRewardAddLoL1/L2/L3` | 8/16/32 | 0.0625/0.125/0.25 | 低于低水位的奖励 |
| `flowCtrlRewardAddHiL1/L2/L3` | 2/4/8 | 0.015625/0.03125/0.0625 | 高于低水位的奖励 |

归一化统一除以 128。

`merge > 0` 时使用 Egress 组，否则使用 Ingress 组；12top 两组数值相同。

> 若采用 `arch_doc` 的硬件口径（49 flit / 64 cycle），中性补充速率应设为 `49/64 ≈ 0.765625`，而不是当前 ESL 代码的 1.0；差异与建议见 §10.6。

### 8.2 奖惩公式

只在超时周期执行：

```
if fc_level != 0:
    idx = abs(fc_level) - 1          # 0,1,2
    if rcv_merge > 0:
        high = egr_high / 128
        low  = egr_low  / 128
    else:
        high = ing_high / 128
        low  = ing_low  / 128

    if fc_level > 0:                 # 惩罚
        if credit_rate > high:
            credit_rate *= punish_mul[idx] / 128.0
        else:
            credit_rate += punish_sub[idx] / 128.0
    else:                            # 奖励
        if credit_rate < low:
            credit_rate += reward_lo[idx] / 128.0
        else:
            credit_rate += reward_hi[idx] / 128.0

    credit_rate = max(2/128.0, credit_rate)
```

要点：

- 惩罚有两个分支：高于高水位时**乘法**快速降速；低于/等于高水位时**加法**小幅降速。
- 奖励有两个分支：低于低水位时**大步**提速；否则**小步**提速。
- 单方向速率有绝对下限 `2/128 ≈ 0.015625`。
- 12top 水位均为 0.28125；初始速率 1.0，通常走“惩罚乘法 / 奖励小步”分支。

### 8.3 总速率钳位

只要任一方向超时（shared 模式下两个方向同超时），就执行总速率钳位：

```
cmin = (rcv_merge > 0 ? egr_min : ing_min) / 128   # 0.5625
cmax = (rcv_merge > 0 ? egr_max : ing_max) / 128   # 1.0

total = credit_rate[CC] + credit_rate[CW]
clamped = clamp(total, cmin, cmax)

if shared_bucket:
    credit_rate[CC] = credit_rate[CW] = clamped / 2
else:
    if total > 0:
        credit_rate[d] = credit_rate[d] / total * clamped
```

要点：

- 钳位对象是**两个方向之和**，不是单方向。
- shared 模式直接均分；非 shared 模式按比例缩放。
- 12top total 上限 1.0 表示每 NI **平均** 1 个 flit/cycle 的令牌预算；`maxSplitNum=2` 的端口可以在同一周期向 CC/CW 各注入一个（一次消耗 2 个令牌），桶容量 8.0 允许短期突发，但长期平均不超过 1 flit/cycle。
- 初始 `credit_rate[CC]=credit_rate[CW]=1.0`，总速率 2.0；第一次超时即使 `fc_level=0`，也会被钳位到 1.0，即每方向 0.5（shared）或 0.5/0.5（非 shared 按比例）。这是重要的启动瞬态。

### 8.4 首次超时示例（12top，shared，无远端消息）

`cnt_window=64`，尚无样本、尚未收到远端/merge 消息：

- 第 64 拍：`timeout=true`；
- 平均全 0 → `rcv=0, own=0, rcv_merge=0` → `calc_fc=7`；
- 查表 row 0 col 7 = -1 → 奖励 1 级；
- 当前每方向 1.0 > low 0.28125 → 加 `reward_hi[0]=2/128=0.015625` → 1.015625；
- 总速率 2.03125 → 钳位到 1.0 → 每方向 0.5；
- 本周期末令牌补充使用新速率 0.5+0.5=1.0。

所以“无拥塞”稳态是每方向 0.5、总 1.0，令牌桶保持满或按注入消耗后每周期补 1.0。

### 8.5 惩罚示例

设当前每方向 0.5，`rcv_merge=0, rcv=7, own=0`：

- `calc_fc=14` → 表 row0 col14 = 3 → `fc_level=3`，`idx=2`；
- 0.5 > high 0.28125 → `0.5 * 64/128 = 0.25`；
- 总速率 0.5 → 钳位到下限 0.5625 → 每方向 0.28125；
- 之后每周期总令牌 0.5625，若持续每周期注入 1 个，令牌桶会逐步耗尽并周期性阻塞，平均注入率约 0.5625 flit/cycle。

### 8.6 奖励示例

设当前每方向 0.28125，`fc_level=-3`：

- 0.28125 不低于 low（相等，走 else）→ 加 `reward_hi[2]=8/128=0.0625` → 0.34375；
- 总 0.6875，在 [0.5625,1.0] 内，不钳位；
- 下一次继续奖励，直到总速率回到 1.0。

若当前速率低于 low，则使用 `reward_lo`（更大步长）加速恢复。

### 8.7 非 shared 模式

- 每个方向独立生成令牌；
- 总速率钳位后按比例缩放；
- 若某方向被惩罚到很低，另一个方向可能获得更大份额；
- half-ring 的令牌消费会同时扣两个方向（见 §9），因此两桶可能不同步。

---

## 9. 步骤六：令牌生成

### 9.1 令牌桶更新

`fc_en=true` 时，每周期 NI `workFc` 最后执行：

```
if shared_bucket:
    token[CC] = min(token[CC] + credit_rate[CC] + credit_rate[CW], token_cap)
    token[CW] = token[CC]
else:
    for d in {CC, CW}:
        token[d] = min(token[d] + credit_rate[d], token_cap)
```

要点：

- 初值：`token[CC]=token[CW]=token_cap`（**满桶启动**，允许初始突发）。
- 12top REQ 配置为 8.0；`arch_doc` 口径为 4.0，见 §10.6。
- shared 模式：总补充量是两个方向速率之和，两个桶保持相等。
- 非 shared：每方向独立补充。
- 令牌是浮点数，允许小数；上限 `token_cap`（12top 8.0）。
- 补充发生在超时评估之后，因此新速率在本周期末即生效。

### 9.2 注入门控

在 CS 数据仲裁、候选 flit 准备发送前：

```
if fc_en
   and not swap_active
   and not steady
   and token[d] < 1:
       fail_by_fc = true
       block candidate
```

- `swap_active = l1_swap || l2_swap`：swap 期间不做流控门控。
- `steady`：稳态旁路，true 时既不门控也不扣令牌。
- 12top `flowCtrlSteadyEn false`，`steady` 恒为 false（初始化 false，且只有超时分支可能置 true；配置关闭时条件不成立）。
- 门控只看目标方向 `d` 的令牌。

### 9.3 令牌消费

在候选 flit 真正从输入 buffer 弹出、进入 highway 时：

```
if not swap_active and fc_en and not steady:
    assert(token[buffer_dir] >= 1)
    token[buffer_dir] -= 1
    if half_ring or shared_bucket:
        token[1 - buffer_dir] -= 1
```

- 正常情况下 `buffer_dir == d`；swap 状态下跳过。
- 门控检查的是 `highway_dir`（即 `d`），消费扣的是 `buffer_dir`。12top `inputHighwayRedirectEn=false` 且非 swap 时两者相同；若启用输入重定向，二者可能不同，参考实现会“按 d 门控、按 buffer_dir 扣桶”。
- shared 模式：一次注入同时扣两个桶（保持它们相等，等价于一个共享桶）。
- half-ring：即使非 shared，也扣两个桶。
- 断言只保证**被选中的桶** `token[buffer_dir] >= 1`。在 half-ring 且非 shared 时，另一个桶可能小于 1，被扣后变成负数；参考实现没有下限钳位。12top top ring 是 FullRing，不会触发；外部实现若支持 half-ring，应显式记录这一行为（复刻为有符号 double，或钳到 0 并标注差异）。
- 外部实现应保留 `token[buffer_dir] >= 1` 的不变量检查（或至少记录违规）。

### 9.4 令牌轨迹示例（12top，shared，无拥塞）

- 初始：token=8.0，rate=1.0/1.0；
- 第 64 拍后：rate=0.5/0.5，总补充 1.0/cycle；
- 若 NI 每周期注入 1 个：token 每周期净变化 0，保持 8.0（稳态不限速）；
- 若 rate 被惩罚到总 0.5625，而 NI 仍每周期注入 1 个：token 每周期净减 0.4375，约 18 个周期后低于 1 并开始周期性门控；
- 这体现了“稳态可满速、突发可吸收、持续过载才降速”的设计。

### 9.5 令牌不足时的行为

- 被门控的候选 flit 留在输入 buffer，不丢弃；
- 本周期该方向计为 `fail_all`，且 `fail_no_fc=false`；
- 门控本身会推高 `fail_all`，但 `fail_no_fc` 不变，因此不会形成正反馈；
- 下一周期若令牌 ≥1，重新参与仲裁。

---

## 10. 配置解析与 12top 取值

### 10.1 文件加载顺序

每个 `(ring, channel)` 的 `TRingConfig` 依次加载：

1. `ring_cfg/Network_parameter_common.csv`（必须存在）
2. `ring_cfg/Network_parameter{ring_id}.csv`（基础拓扑）
3. `ring_cfg/Network_parameter{ring_id}.csv_{Channel}`（通道专属，如 `_Req`）

后加载的内容优先生效：标量键（如 `flowCtrl_En`、`flowCtrlWindow_For_ALLCS`）后加载覆盖先加载；列表键（如 `flowCtrl_For_CS`）追加；`flowCtrlLevel`/`flowCtrlMergeLevel` 每次出现会先清空再追加。

通道名来自 `CHANNEL_INDEX_NAME[channel]`：`Req/Rsp/Snp/Dat`；数字子通道后缀会被去掉（`Rsp0 → Rsp`）。

### 10.2 流控配置键

| 键 | 作用 |
| --- | --- |
| `flowCtrl_En` | **ring 级总开关**；false 时所有 NI 流控关闭 |
| `flowCtrl_For_ALLCS` | 是否对所有 CS 应用流控 |
| `flowCtrlRate_For_ALLCS` | 解析但当前实现未使用（见 §15） |
| `flowCtrlWindow_For_ALLCS` | 统计窗口/超时周期 |
| `flowCtrlTimeoutLine_For_ALLCS` | 滑动窗口样本容量计算 |
| `flowCtrlLevel` | 主等级阈值列表 |
| `flowCtrlSpreadCnt` | FC 消息传播跳数 |
| `flowCtrlUseNoFlowctlFailRate` | 发送等级用“排除 FC 的失败”还是“全部失败” |
| `flowCtrlOwnUseTotalFailRate` | 本地等级用“全部失败”还是与发送等级同源 |
| `flowCtrlSharedBucket` | CC/CW 是否共享令牌桶 |
| `flowCtrlTokenBucketCap` | 令牌桶上限 |
| `flowCtrlEgr/IngCreditRateMax/Min_For_ALLCS` | 总速率上下限 |
| `flowCtrlMerge_For_ALLCS` | 是否启用 merge 流控 |
| `flowCtrlMergeRate/Window/TimeoutLine_For_ALLCS` | 解析但当前 NI 未使用 |
| `flowCtrlMergeLevel` | merge 等级阈值 |
| `flowCtrlLevelTableRow` | 等级表行 |
| `flowCtrlEgr/IngCreditRateHigh/LowWater_For_ALLCS` | 奖惩分支水位 |
| `flowCtrlPunishMulL1..L3` | 惩罚乘法系数 |
| `flowCtrlPunishSubL1..L3` | 惩罚加法系数 |
| `flowCtrlRewardAddLoL1..L3` | 低水位奖励 |
| `flowCtrlRewardAddHiL1..L3` | 高水位奖励 |
| `flowCtrlSteadyEn` | 是否允许 steady 旁路 |
| `flowCtrl_For_CS` 等 | 按 CS/端口的细粒度配置 |

`flowCtrl_For_CS` 的字段顺序：
`CS_ID local_port up_mask down_mask rate window`。
`flowCtrlMerge_For_CS` 顺序类似。
12top 未使用按 CS 的细粒度配置，全部走 `_For_ALLCS`。当前参考代码的 per-CS 分支存在索引/调用偏差（见 §15 #17）；外部实现若要支持细粒度配置，应按“csId + localPort”正确寻址，不要复刻该分支。

### 10.3 12top top die REQ 通道关键值

`parameter_AI_top/ring_cfg/Network_parameter0.csv_Req:29-47`（ring1 相同）：

| 键 | 值 |
| --- | --- |
| `flowCtrl_En` | **false** |
| `flowCtrl_For_ALLCS` | true |
| `flowCtrlRate_For_ALLCS` | 49（未使用） |
| `flowCtrlWindow_For_ALLCS` | 64 |
| `flowCtrlTimeoutLine_For_ALLCS` | 128 |
| `flowCtrlLevel` | 8 16 24 32 40 48 56 |
| `flowCtrlSpreadCnt` | 8 |
| `flowCtrlUseNoFlowctlFailRate` | true |
| `flowCtrlSharedBucket` | true |
| `flowCtrlTokenBucketCap` | 8.0 |
| `flowCtrlEgrCreditRateMax/Min` | 128 / 72 |
| `flowCtrlIngCreditRateMax/Min` | 128 / 72 |
| `flowCtrlMerge_For_ALLCS` | true |
| `flowCtrlMergeRate/Window/TimeoutLine` | 49 / 64 / 128（未使用） |
| `flowCtrlMergeLevel` | 8 16 24 32 40 48 56 |

`Network_parameter_common.csv:8-36`：

| 键 | 值 |
| --- | --- |
| `flowCtrlLevelTableRow` 0..7 | 见 §6.5 |
| `flowCtrlEgr/IngCreditRateHigh/LowWater` | 36 / 36 / 36 / 36 |
| `flowCtrlPunishMulL1/L2/L3` | 112 / 96 / 64 |
| `flowCtrlPunishSubL1/L2/L3` | -2 / -4 / -8 |
| `flowCtrlRewardAddLoL1/L2/L3` | 8 / 16 / 32 |
| `flowCtrlRewardAddHiL1/L2/L3` | 2 / 4 / 8 |
| `flowCtrlOwnUseTotalFailRate` | false |
| `flowCtrlSteadyEn` | false |

### 10.4 bottom die / 其他通道

- bottom `Network_parameter_common.csv` 只有 4 行（`reservedChangeRingSlot*`、`inoutStatWin*`），没有流控键；
- bottom `Network_parameter{0..27}.csv_Req` 与 `_Snp` 没有 `flowCtrl*`；
- 因此 bottom die 的流控总开关保持默认 `false`，没有等级表、没有水位/奖惩参数；即使只加 `flowCtrl_En true`，缺少 `flowCtrl_For_ALLCS` 也不会启用任何 NI；
- top 的 RSP/SNP/DAT 通道也没有 `flowCtrl_En` 和等级参数。

**不要**在不具备 `flowCtrlLevel`、`flowCtrlLevelTable` 的通道/ die 上强行启用流控：总速率仍会被默认上下限钳位（默认 min 2/128、max 128/128），但等级表为空会导致 `fc_level=0`，行为退化为“固定 0.5/0.5 + 令牌桶”，与预期不符。

### 10.5 启用检查清单

若外部模型要在 12top 上启用 top REQ 流控：

1. 把 `Network_parameter{0,1}.csv_Req` 的 `flowCtrl_En` 改为 true；
2. 确认 `flowCtrl_For_ALLCS true`；
3. 确认 `flowCtrlLevel`、`flowCtrlLevelTableRow` 存在且维度正确（8 行 × 15 列）；
4. 确认 `flowCtrlSharedBucket`、`flowCtrlTokenBucketCap`、`flowCtrlSpreadCnt` 符合实验意图；
5. 若需要 merge 流控，确认 `flowCtrlMerge_For_ALLCS true`；
6. 全局 FCU 保持关闭，除非同时实现 SMMU/HA 侧；
7. 记录启用后的性能变化，不要把它当作 12top af01 基线。

配置在 NI 构造时由 `setFlowCtrlConfig()` 一次性读取；运行中修改配置文件或 CS 配置字段不会自动生效，需要重建模型。

### 10.6 与 arch_doc 高层描述的差异

`arch_doc/index_zh.html`（Ring 公平性说明）给出的口径是：`m_flowCtrlTokenBucketCap = 4.0`、按 `flowCtrlRate_For_ALLCS 49` flit / `flowCtrlWindow_For_ALLCS 64` cycle 补充、8×16 惩罚表。与当前 DV200 代码/配置对比：

| 项 | arch_doc | 当前代码/12top 配置 | 说明 |
| --- | --- | --- | --- |
| 令牌桶上限 | 4.0 | top REQ 为 8.0；`TCsConfig` 默认 4.0 | `_Req` 配置覆盖默认值 |
| 补充速率 | 49 flit / 64 cycle ≈ 0.765625/cycle | 解析 49，但 `m_flowCtrlRateBase` 随后被覆盖为 1.0，未参与控制 | 实际中性总速率为 1.0/cycle（首次超时后 0.5+0.5） |
| 惩罚表 | 8×16 | 8 行 × 15 个值（`calc_fc` 0..14） | 配置 `flowCtrlLevelTableRow` 每行 15 个值；若把行号也算一列，文本上可称 8×16 |

建议：

- 默认按**当前 ESL 代码**实现，保证与 12top 基线/日志可对齐；
- 若外部模型的目标是对齐硬件意图而非 ESL，可增加 `hw_rate_mode`：令牌上限 4.0、补充速率 `49/64`，并单独做硬件口径验证；
- 一个可能的口径解释：每方向 `49/128`、shared 模式两方向合并即 `49/64`；这与 arch_doc 的数值吻合，但当前代码把每方向初始速率覆盖为 1.0，因此不能直接据此断定；
- `arch_doc` 的 49/64 是否为硬件真实速率、以及 8×16 是否为笔误，属于**待确认**项，不应在未确认前混入默认模型。

---

## 11. 与 cbusy / 全局 FlowControlUnit 的关系

### 11.1 cbusy

cbusy 是 NI/端口的拥塞指示（0..3），有两个来源：

| 来源 | 计算 | 配置 |
| --- | --- | --- |
| `m_ejectCbusy` | 上一个 `inoutStatWinSize` 窗口内弹出失败数，按 `ejectCbusyThLight/Middle/Heavy` 分级 | `ejectCbusyEn` |
| `bufCbusy` | 弹出时 output buffer 占用率，按 `bufCbusyThd1/2/3` 分级 | `bufCbusyEn` |

cbusy 会：

- 标记到 DAT/RSP flit 的 `flit_cbusy` 字段，随 CHI 返回给源端；
- 在 `global_flow_control_ring_en` 为真时写入全局 FCU。

12top 的 AIC、3DIO 端口 `ejectCbusyEn=false`、`bufCbusyEn=false`；bottom 的 ChangeRing 端口 `ejectCbusyEn=true`，但全局 FCU 关闭。且 cbusy 不参与 NI 令牌桶计算，因此 12top 基线下 cbusy 对 NI 流控没有影响。

### 11.2 全局 FlowControlUnit

`FlowControlUnit`（`esl/MODEL/SoC_MP_1982/include/FlowControlUnit.h`）是一个 SoC 级、按 SoC 时钟运行的最大值汇聚器：

1. **写入**：Ring 在 cbusy > 0 时调用 `writeNocStatus(ring_name, ring_cycle, ring_period, status)`：
   - 仅当新 status 大于当前值时更新 `status/setTime/cycle`；
   - 相同或更低的状态不刷新时间戳。
2. **汇聚**：每个 FCU 周期 `xfer_phase`：
   - 遍历所有 NOC/HA 状态；
   - 对 `current_time >= setTime` 的项取最大值，然后清零；
   - 把最大值压入历史队列，并记录 `ready_cycle = fcu_cycle + latency`；
   - 若上一周期有人读取，弹出最旧项；
   - 历史长度保持在 `latency + 1`。
3. **读取**：`readGlobalStatus()`：
   - 历史为空或队首未到可用周期 → 返回 0；
   - 否则返回队首值，并标记“已读”。
4. **配置**：
   - `global_flow_control_en`：SMMU 是否读取；
   - `global_flow_control_ring_en`：Ring 是否写入/注册；
   - `global_flow_control_ha_en`：HA 是否写入；
   - `global_flow_control_log`：是否输出 `*_flow.log`；
   - `global_flow_control_delay_in_cycle`：聚合延迟（12top 为 10）。
5. **使用方**：
   - SMMU `TChiCaTxnMgr::processCbusyWaterLineGlobal()` 读取并调整 outstanding；
   - HHA `hha_core` 写入 HA 状态；
   - Ring 只写不读。

外部实现若只做 Ring NI 流控，可把全局 FCU 视为可选的系统级外设；12top 基线必须保持关闭，否则会改变 SMMU 行为。

---

## 12. 与 `fc_config.csv` / 旧 `fc_flit` 方案的差异

`ring_model_spec.md` §9.1-§9.3 描述的是另一套流控：

- `fc_config.csv` 的 `FlowCtrlEn/ChannelEn/EjectCtrlEn/InjectCtrlEn`；
- `EMaxCredit/InMaxCredit`；
- `CsFailedInjectCntWindows/CsFailedEjectCntWindows`；
- `InBlockThresh/InBlockCycle`、`EBlockThresh/EBlockCycle`；
- `TNetwork::m_fcNet` 中的 `fc_flit` 反向环传播；
- `BasicRate` 按设备类型的基础速率。

**当前 DV200 Ring 代码没有实现这套机制**：

- `TRing::initializeFcCfg`、`m_fcCfg`、`TNetwork::m_fcNet`、`fc_flit` 在 `esl/MODEL/Ring` 中均不存在；
- `ring_model_spec.md` 引用的 `TRing.cpp:107` 已超出当前文件长度（95 行）；
- `fc_config.csv` 仍存在于 `parameter_AI_top/bottom`，但代码中没有任何解析引用；其 `FlowCtrlEn false`、`EjectCtrlEn false`、`InjectCtrlEn false` 即使实现也是关闭的。

六步与两套方案的对应关系：

| 步骤 | 当前生效实现（本文） | 旧 `fc_config` 方案（未实现） |
| --- | --- | --- |
| 信息统计 | 注入 attempt/succ/fail 窗口计数 | `CsFailedInject/EjectCntWindows`、`InjectStatusCnt` |
| 信息汇聚 | 滑动窗口平均 + 接收表取 max | `m_inFailLevelNet`、窗口末 `updateFcCtrl` |
| 获得流控等级 | 阈值映射 + `flowCtrlLevelTable` | `InBlockThresh/InBlockCycle`、`EBlockThresh/EBlockCycle` |
| 信息传递 | `NetworkFlowCtrl` 反向旁路消息 | `fc_flit` 沿 Highway 反向移位 |
| 调节流控率 | `credit_rate` 奖惩 | `BasicRate` 按设备类型 |
| 令牌生成 | 浮点令牌桶 + `token_cap` | `EMaxCredit/InMaxCredit` |

**实现建议**：以本文的当前实现为准；`fc_config.csv` 只作为历史/硬件线索保留，不要把它当作 ESL 行为依据。若目标硬件 RTL 确实使用 `fc_config` 方案，应与架构团队确认后再单独实现，并在文档中标注“与 ESL 不一致”。

---

## 13. 外部实现建议

### 13.1 分层

```
RingNiFlowController
├── NiFcState[ni]                  # 每个 (ring,ch,sub,cs,port) 一个
│   ├── counters / samples / averages
│   ├── send/own/rcv/merge levels
│   ├── credit_rate / token
│   └── tables
├── FcMessageBus[ring,ch,sub]      # 每个方向的消息 FIFO/slot
└── GlobalFcuAdapter (optional)    # cbusy 汇聚
```

### 13.2 推荐接口

```cpp
struct NiFcState {
    void on_data_arbitration(int dir, bool has_candidate, bool eligible);
    void on_inject_success(int dir, int buffer_dir);
    void on_inject_blocked_by_fc(int dir);
    void on_cycle_stats();       // 累加 flags
    void on_ni_work();           // 采样、汇聚、生成、评估、补令牌
    void on_ni_xfer();           // 接收副本入表、清 flags
    double token(int dir) const;
    bool can_inject(int dir) const;
    bool consume(int buffer_dir);
};
```

### 13.3 确定性

- 汇聚是 max，与遍历顺序无关；但平均/等级是整数或 double，应保持与参考相同的运算顺序（先整数求和再除，double 按相同表达式）。
- 不要用无序容器迭代来决定“谁覆盖谁”；接收表按 `(travel, src_port, src_cs)` 唯一定位，天然确定。
- 消息 FIFO 必须按到达顺序处理；同一周期同一方向最多一条。
- 浮点比较用与参考相同的阈值（`>`、`<`），不要引入 epsilon。

### 13.4 性能

- FC 消息只在等级变化时产生，频率远低于数据 flit；
- 每 NI 状态约几百字节，12top 全芯片启用也在 MB 以内；
- 关闭时直接 `return`，不进入任何窗口/令牌逻辑，保证与基线零差异。

### 13.5 分阶段实现

1. **Phase 0**：关闭态旁路（必须首先通过基线对齐）。
2. **Phase 1**：统计、窗口、等级映射、credit rate、令牌桶（单 ring 本地闭环）。
3. **Phase 2**：主 FC 消息生成/传播/接收表。
4. **Phase 3**：merge FC 消息。
5. **Phase 4**：全局 FCU/cbusy（可选）。

---

## 14. 验证与验收

### 14.1 单元测试

| 测试 | 用例 | 期望 |
| --- | --- | --- |
| 窗口采样 | window=64，从第 1 拍开始持续事件 | 超时在 64/128/192；采样在 65/130/195 |
| 样本容量 | timeout_line=128, window=64 | 容量 2；平均使用最近 2 个样本 |
| 整数平均 | 样本 8、9 | 平均 8，不是 8.5 |
| 主等级边界 | avg=7/8/15/16/55/56 | 0/1/1/2/6/7 |
| merge 等级边界 | avg=8/9 | 0/1（严格大于） |
| 综合等级 | (0,0,0)/(0,7,0)/(0,0,7)/(0,7,7) | 7/14/0/7 |
| 等级表 | 全 8×15 单元 | 与 §6.5 一致 |
| 首次超时 | 无样本，12top shared | 速率 0.5/0.5，总 1.0 |
| 强惩罚 | rate=0.5，fc_level=3 | 单方向 0.25 → 钳位后 0.28125 |
| 奖励 | rate=0.28125，fc_level=-3 | +0.0625 → 0.34375 |
| 令牌初值 | 新建 NI | token=8.0 |
| 令牌门控 | token=0.9 | 候选被阻塞，fail_no_fc 不增加 |
| 令牌消费 | shared，token=1.0 | 扣两个桶各 1 |
| 消息方向 | CC 拥塞 | 消息走 CW，接收端控制 CC |
| 传播范围 | spread=8，21 CS | 主表 8 个接收点，merge 7 个 |
| 回绕 | CS 数 ≤ spread（如 7 或 8 CS、spread 8） | 源 CS 收到一次自己的消息后丢弃 |
| 关闭态 | fc_en=false | 无消息、无门控、无扣令牌 |

### 14.2 集成测试

1. **关闭态基线**：12top af01，外部模型与 ESL 均关闭流控；要求 flit 数、周期数、端到端延迟分布一致（按 `10_verification.md` 门槛）。
2. **启用冒烟**：top REQ 开启流控，跑短周期；要求无死锁、无 flit 丢失/重复、令牌不为负、速率在 `[min,max]` 内。
3. **合成拥塞**：3~5 个 CS 的小环，人为让某 NI 弹出失败；观察：
   - 源端等级上升；
   - FC 消息沿反方向传播；
   - 远端 credit rate 下降；
   - 拥塞解除后等级回落、速率恢复。
4. **FC 日志对比**：若 ESL 也启用流控，按 `TFlowCtrlLog` 列逐项对比；12top 默认两侧日志都只有表头，不能用于验证流控。
5. **全局 FCU**：默认关闭；若开启，检查 `*_flow.log` 的 `AGGR_MAX`/`READ_GLOBAL` 序列与 SMMU 行为。

### 14.3 不变量

- `token[d] <= token_cap`；
- 成功注入时 `token[buffer_dir] >= 1`；
- 12top FullRing/shared 模式下 `token[d] >= 0`；half-ring 非 shared 时另一桶可能为负（参考行为，见 §9.3）；
- `credit_rate[d] > 0`，且总速率在钳位后落在 `[min,max]`；
- 消息 `spreadCnt` 单调递减，不无限循环；
- 接收表值在 0..7；
- `calc_fc` 在 0..14；
- 计数器单调不减（除显式复位）。

### 14.4 观测

外部模型应输出与 ESL 同列的 CSV：

```
Time,Cycle,CSId,Port,Dir,
InjSuccCnt,InjAttemptCnt,InjPhysFailCnt,InjFcFailCnt,InjFcFailRate,
InjSuccAvg,RcvInjFcLevel,RcvEjtFcLevel,
CalcFcLevel,TokenBucketDepth,OwnFcLevel,FcCreditRate,DevType
```

列语义：

| 列 | 含义 |
| --- | --- |
| `InjSuccCnt/InjAttemptCnt/InjPhysFailCnt/InjFcFailCnt` | 最近一个窗口的增量（`slide.back()`），不是累计值 |
| `InjFcFailRate` | `fcFail / attempt`，attempt=0 时为 0 |
| `InjSuccAvg` | 成功数的窗口整数平均 |
| `RcvInjFcLevel` | `rcv_fc[d]` |
| `RcvEjtFcLevel` | `rcv_merge`（历史命名，实际是 merge 等级） |
| `CalcFcLevel` | `calc_fc[d]` |
| `TokenBucketDepth` | `token[d]` |
| `OwnFcLevel` | `own_fc[d]` |
| `FcCreditRate` | `credit_rate[d]` |

输出条件：`timeout[d]==true` 且该方向样本队列非空；每个超时周期、每个方向一行。关闭流控时无数据行。

`Time` 列 = `cycle / nocFrequency`（`nocFrequency` 以 GHz 计，结果为 ns）；`Cycle` 是 CS 本地周期计数。

---

## 15. 已知偏差、死代码与复刻建议

以下均为当前参考实现的真实行为，外部实现应在“兼容模式”下复刻；若以修正后的架构模型为目标，应逐项记录差异。

| # | 现象 | 影响 | 建议 |
| --- | --- | --- | --- |
| 1 | `fail_no_fc` 归属使用 `tryLocalToWay` 轮询结束后的 `inPort`，双 NI CS 可能记错 NI | 影响等级统计 | 提供 `legacy_fail_attribution` 开关 |
| 2 | 采样周期 65/130…，超时周期 64/128… | 首次评估无样本；反应延迟 | 复刻采样/超时检查顺序 |
| 3 | 平均为整数向下取整 | 阈值边界与浮点实现不同 | 使用整数平均 |
| 4 | `flowCtrlRate_For_ALLCS` 被解析后覆盖为 1.0，未使用 | 改 rate 不生效 | 忽略该键或标注 |
| 5 | `flowCtrlMergeRate/Window/TimeoutLine` 被解析但 NI 未使用 | merge 评估沿用主窗口 | 不要用 merge 独立窗口 |
| 6 | `own_succ` 计算但不参与公式 | 仅日志/历史残留 | 可省略，或保留不参与 |
| 7 | `m_injectFailNoFlowCtrlFlagWindow`/`AllFlagWindow` 初始化但未使用 | 无行为影响 | 可省略 |
| 8 | 主表接受 `spreadCnt>=0`（恒真），merge 表只接受 `>0` | 主表覆盖 8 跳，merge 覆盖 7 跳 | 按 §7.4 复刻 |
| 9 | 复制体 `ready_time` 未在入表时检查 | 副本同周期入表 | 忽略该字段 |
| 10 | 消息绕回源 CS 时会先交付给源 NI 再丢弃 | 小环可能出现自反馈 | 按 §7.3 顺序复刻 |
| 11 | 关闭时 `xferFc` 不清理标志/计数器继续累加 | 关闭态无行为影响 | 可旁路；若运行中动态开启需先复位 |
| 12 | `m_flowCtrlSteady` 只在超时分支更新 | 开启 steady 后最多一个窗口才进入旁路 | 复刻更新时机 |
| 13 | `m_flowCtrlTotal` 等性能统计可能溢出 | 不影响控制 | 用 64 位或忽略 |
| 14 | 超时/采样使用 `uint32` 计数器 | 超长仿真可能回绕 | 外部用 64 位并在样本处截断 |
| 15 | `flowCtrlMergeEn` 为 false 时 merge 表不更新但旧值仍保留 | 运行中关闭 merge 会保留最后值 | 配置只在初始化时生效 |
| 16 | i-tag 处理路径用 `token[0]` 门控且不置 `fail_by_fc` | CW 注入可能被 CC 令牌误挡；该类失败计入物理失败 | 若启用 i-tag，按参考行为复刻 |
| 17 | `flowCtrl_For_CS` 分支误调 `setUpNiFlowCtrlMerge`，且用 `m_csList.at(i)` 而非 `csId` | 细粒度配置可能错误启用 merge/错配 CS | 12top 不使用；外部按正确语义实现并标注 |
| 18 | half-ring 非 shared 时一次注入扣两个桶，另一桶可能为负 | 令牌状态可低于 0 | 12top FullRing 不触发；支持 half-ring 时决定复刻或钳位 |
| 19 | 门控看 `highway_dir`、扣令牌看 `buffer_dir`；`inputHighwayRedirectEn` 可令二者不同 | 可能“通过 d 的门控、扣另一个桶” | 12top 默认 false；外部按参考顺序实现 |
| 20 | `fail_by_fc` 是 NI 级单 bool，不分方向 | 双方向同周期时物理失败可能被归为 FC 失败 | 提供 per-direction 兼容开关 |

---

## 16. 源码与配置索引

### 16.1 源码

- `esl/MODEL/Ring/include/TNetworkInterfaceBase.h:222-374`：全部流控状态与接口。
- `esl/MODEL/Ring/src/TNetworkInterfaceBase.cpp:737-790`：`workFc`/`xferFc` 主流程。
- `esl/MODEL/Ring/src/TNetworkInterfaceBase.cpp:792-822`：配置装载。
- `esl/MODEL/Ring/src/TNetworkInterfaceBase.cpp:856-953`：接收表/merge 表汇聚。
- `esl/MODEL/Ring/src/TNetworkInterfaceBase.cpp:955-1134`：发送等级、merge 等级生成。
- `esl/MODEL/Ring/src/TNetworkInterfaceBase.cpp:1136-1216`：窗口采样、超时。
- `esl/MODEL/Ring/src/TNetworkInterfaceBase.cpp:1218-1359`：综合等级、credit rate。
- `esl/MODEL/Ring/src/TNetworkInterfaceBase.cpp:1365-1381`：令牌补充。
- `esl/MODEL/Ring/src/TNetworkInterfaceBase.cpp:1384-1530`：初始化。
- `esl/MODEL/Ring/src/TNetworkInterfaceBase.cpp:449-483`：成功注入扣令牌。
- `esl/MODEL/Ring/src/TCsHighWay.cpp:695-820`：注入仲裁、令牌门控、失败标志。
- `esl/MODEL/Ring/src/TCsHighWay.cpp:962-1077`：CS work/xfer 顺序。
- `esl/MODEL/Ring/src/TCsHighWay.cpp:1485-1706`：FC 消息发送/转发/交付。
- `esl/MODEL/Ring/include/chi_ring_common.h:797-827`：`NetworkFlowCtrl`。
- `esl/MODEL/Ring/src/TFlowCtrlLog.cpp:19-64`：日志列与格式。
- `esl/MODEL/Ring/src/TCrossStation.cpp:454-492`：配置 setter。
- `esl/MODEL/Ring/src/TRingConfig.cpp:285-470`：配置解析；`:638-672` 默认值。
- `esl/MODEL/Ring/src/TNetwork.cpp:189-273`：按 ring 应用流控配置。
- `esl/MODEL/SoC_MP_1982/include/FlowControlUnit.h:12-169`：全局 FCU。
- `esl/MODEL/SoC_MP_1982/src/SoC_MD.cpp:158-161,755,768`：FCU 实例化与相位。

### 16.2 配置

- `parameter_AI_top/ring_cfg/Network_parameter{0,1}.csv_Req:29-47`：top REQ 流控参数。
- `parameter_AI_top/ring_cfg/Network_parameter_common.csv:8-36`：等级表、水位、奖惩、steady。
- `parameter_AI_top/ring_cfg/Network_parameter{0,1}.csv`：拓扑、CS 数、链路延迟。
- `parameter_AI_bottom/ring_cfg/Network_parameter_common.csv`：无流控参数。
- `parameter_AI_{top,bottom}/fc_config.csv`：旧方案配置，当前代码不使用。
- `soc_md.cfg:23-27`：全局 FCU 开关与延迟。

### 16.3 相关文档

- `docs/dv200_external_impl/03_ring_noc.md` §5：Ring 流控/U-turn/swap 总览。
- `docs/dv200_external_impl/10_verification.md`：验收门槛与日志口径。
- `arch_doc/index_zh.html`（Ring 公平性说明）：高层口径，与当前代码存在 §10.6 的差异。
- `esl/MODEL/Ring/doc/ring_model_spec.md` §9：包含旧 `fc_config`/`fc_flit` 描述，阅读时以本文 §12 为准。
