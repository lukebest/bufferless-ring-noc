# 03 Ring / NoC（周期精确）

> 依据：`esl/MODEL/Ring/doc/ring_model_spec.md`（权威微架构）、12top `ring_cfg/` 配置、`chi_interface`。
> 数值基线：`01_system_config.md`。本文只定义外部实现需要的接口、状态机与验收口径。

## 1. 实现边界

**必须建模**

- 每个 die 的 `TMultiRing`：H/V ring、CS、Highway（CC/CW）、NI 输入/输出缓冲、credit。
- 设备接入（AIC/COC/HA/3DIO/D2D/D2U/STARS）、RBRG 跨环、1-hop/2-hop/V-detour 路由。
- L1/L2 swap、U-turn、leaf-tag/i-tag 的流控效果（至少保留计数与触发条件）。
- 每 die 的 ring 频率（top 2.5 / bottom 1.8 GHz）与跨域接口。

**不要求**

- 逐 bit 复刻 C++ 类层次；也不要求复刻 log 文本格式。
- 多播/DMT 的全部边界情况；12top 默认 af01 不依赖。

## 2. 12top 拓扑

### 2.1 TOP die（每颗）

| 项 | 值 | 依据 |
| --- | --- | --- |
| ring 数 | 2（`ring_cnt 2`，`Hring_cnt 2`，两条都是 H ring） | `parameter_AI_top/ring_cfg/manyring.csv:2-3` |
| CS/ring | 21 | `Network_parameter{0,1}.csv CS_NUM 21` |
| 设备 | 20 AIC CA port（`0x0-0x13`）+ 16 COC ring port（`0x40-0x4f`） | `manyring.csv:7-54` |
| NI/die | 36（20+16） | 同上 |
| 子通道 | REQ 1 / RSP 2 / SNP 1 / DAT 2 | `manyring.csv:1` |
| 跨 die | 无 ring 级 3DIO ConnectDev；3DIO 流量经 COC 的 IO port | `manyring.csv` |

AIC port `0x0-0x13`：偶数在 ring0，奇数在 ring1（`manyring.csv:7-27`）。COC port `0x40-0x4f`：8 组 `portIdGroup`，每组 2 个 port 挂在同一条 ring 的两个位置（`manyring.csv:29-54`）。

### 2.2 BOTTOM die（每颗）

| 项 | 值 | 依据 |
| --- | --- | --- |
| ring 数 | 28：H0-11（12）+ V12-27（16） | `parameter_AI_bottom/ring_cfg/manyring.csv:2-3` |
| CS/die | 840 | 28 个 `Network_parameter{0..27}.csv` 的 `CS_NUM` 之和（`ring_cfg/`） |
| 设备 | 96 HA + 96 3DIO + 32 D2D + 16 D2U + 1 STARS = 241 | `manyring.csv` ConnectDev 计数 |
| NI/die | 434 | `manyring.csv` ConnectDev：193 个 8-UP（1x2，2 NI）+ 48 个 4-UP（1x1，1 NI） |
| ConnectPoint | 192（96 cc + 96 cw） | `manyring.csv` |
| swap 主环 | `swapMainRing 0 1 12 13` | `manyring.csv:10` |
| 路由策略 | `routingStrategy1Hop 2`、`routingStrategy2Hop 0` | `manyring.csv:5-6` |
| `aic3dioAllTgtEn` | 1 | 同上 `:12` |

HA/3DIO/D2D/D2U/STARS 的端口段见 `01` §3.2。

### 2.3 环间连接（RBRG）

- `ConnectPoint` 在 `manyring.csv` 中定义，每项含 4 个通道（REQ/RSP/SNP/DAT）的 `(srcRing, srcCs, srcPort, dstRing, dstCs, dstPort)`；解析为 `TConnectNode`。
- 两侧各创建一个 `TNetworkInterfaceRbrg`，直接互指，不经过 `TBridge` 调度（`ring_model_spec.md` §4.3）。
- 每个 ConnectPoint 在两侧共 12 个 channel/sub-channel 端点；bottom die 共 192 ConnectPoint → 2304 个 RBRG NI。
- Ring 级最短路径：构造期用 Floyd 计算 `ringDist[ch][src][dst]` 与 `ringToRingNextRing`（§4.4）。

## 3. Flit 与端口

### 3.1 NetworkFlit

外部实现至少保留（`ring_model_spec.md` §5.1；`chi_ring_common.h:313`）：

| 字段 | 用途 |
| --- | --- |
| `flit_id` | 全局唯一，trace 关联 |
| `inject_time`, `ready_time` | 延迟统计 |
| `valid` | 空 flit/占位 |
| `channel` | REQ/RSP/SNP/DAT |
| CHI 载荷 | 见 `02` §5.2 |
| `route`（`pRoute/routeLevel/routeSelect/tgtPortId`） | 路由决策 |
| `tgt_cs`, `tgt_port`, `outport_id` | 目的与输出 |
| `sender_tagged/dest_port_tagged/push_tagged` | i-tag/leaf-tag/push |
| `inter_ring_reserved/vc_reserved/change_ring_reserved` | 跨环 slot |
| `is_multicast/multicast_grp_num`、`is_dmt_broadcast` | 多播/DMT（可选） |
| `can_uturn/uturn_times` | U-turn |

### 3.2 NI 缓冲与 credit

三级输入缓冲：Share → Split（CC/CW）→ Input Head；输出侧 `outputBuf` + credit 队列。

| 端口 | 共享深度（REQ/RSP/SNP/DAT） | 说明 |
| --- | --- | --- |
| AIC | 13 / 9 / 13 / 11 | `port_aic.toml` |
| COC | 14 / 14 / 14 / 22 | `port_coc.toml` |
| HA | 14（common） | `port_ha.toml:7`；inLatency 2 |
| 3DIO | 18 / 14 / 18 / 16 | `port_3dio.toml` |
| SLLC D2D | 12 / 12 / 12 / 14 | `port_sllc_d2d.toml` |

信用必须守恒：`sent + available = depth`；每消费一个 flit，在 `crdReadyTime` 后归还（`ring_model_spec.md` §5.4）。

### 3.3 单跳时序

```
设备 CHIPort → TBridge::storeFlitFromOutside (work)
             → pick_NI → NI Share
             → Share→Split→Head (work)
             → candidateArb → Highway
             → 逐 CS 传递（outLatency/inLatency）
             → 目的 NI outputBuf
             → TBridge::getFlitFromNI → 设备 CHIPort (xfer)
             → sendCredit
```

实现时：注入/弹出各 1 个周期（除配置 latency）；Highway 逐 CS 推进；弹出失败走 U-turn。参考 §5.5。

## 4. 路由

| 类型 | 规则 |
| --- | --- |
| 0-hop | 同 ring：沿 CC/CW 最短方向 |
| 1-hop | H↔V：经唯一/最短 ConnectPoint |
| 2-hop | V→H→V：按 `ringToRingNextRing` 选中间 ring |
| V-detour | 拥塞时绕行 V ring；由 `vring_detour_3dio_map`/`SpecialRoute` 配置 |
| 自适应 | `adaptRouteFlag/Threshold` 在候选方向间切换 |
| WRR | D2U/多端口按 `wrrD2uWeight` 加权轮询 |

`routingStrategy1Hop` 取值：0/1/2/3/4 分别对应“第一段最短/第二段最短/总路径最短/H 最短/V 最短”；12top bottom 用 2。`routingStrategy2Hop=0` 表示“1+3 段最短”。

## 5. Swap / U-turn / 流控

### 5.1 L1 swap（NI 级）

- 触发：ingress 阈值（`l1SwapIngressTh`）、out buffer 高低阈值（`l1SwapOutBufferThHigh/Low`）、in buffer 退出阈值。
- 约束：`maxSplitNum==2 ↔ l1SwapDirection==2`；`l1SwapEn=true` 要求 `insertAfterRemoval=true`（先下后上）。
- SLLC D2D 端口：`l1SwapDirection=2`、`IngressTh=32`、OutBuffer 3/5。
- `maxSplitNum<2` 节点在 swap 态必须满足“一上一下”；input buffer 空时例外。

### 5.2 L2 swap（主环级）

- `swapMainRing 0 1 12 13`；触发阈值 `l2SwapInOutTh=64`，持续 `l2SwapDuration=42` 周期。
- `l2SwapEnterByIngress` 默认 true（`TPortConfig.cpp:281`）。
- 实现为环级方向翻转状态机；swap 期间保持 credit 不丢。

### 5.3 U-turn / Push / leaf-tag

- 弹出失败 → 本地 CS 反向重注入（`can_uturn`，`uturn_times++`），HalfRing 端点尤其重要。
- Push：高 QoS flit 可抢占普通 slot（`pushEn0-3/highQosLevel/pushSlotCnt`）。
- leaf-tag/i-tag：限制跨环/跨 ring slot 占用；第一版可只保留计数与阻塞行为，不做逐 bit tag 语义。

### 5.4 拥塞与反压

- Eject 反压：目的 NI `outputBuf` 满 → Highway 不弹出/U-turn。
- Inject 反压：NI Share 满 → 对设备 credit 不足。
- cbusy：端口级反压信号（`ejectCbusyEn/bufCbusyEn`），第一版可简化为“占用率阈值 → 降速”。
- NI 级 token bucket 流控：12top 默认关闭（`flowCtrl_En false`）；完整六步方案见 `13_ring_ni_flow_control.md`。
- 全局流控 `FlowControlUnit` 默认关闭（`global_flow_control_en false`），不实现。

## 6. 配置解析

| 文件 | 关键字段 |
| --- | --- |
| `manyring.csv` | `sub_channel_cnt`、`ring_cnt`、`Hring_cnt`、`ConnectDev`、`ConnectPoint`、`SpecialRoute`、`portIdGroup`、`swapMainRing`、`routingStrategy*`、`aic3dioAllTgtEn` |
| `Network_parameter{i}.csv` | `CS_NUM`、`Node_list`、`Topology`、`Link (CS a p)(CS b q) latency dir` |
| `port_*.toml` | `shareBufferDepth`、`splitBufferDepth`、`inLatency/outLatency`、`maxSplitNum`、`NI2DeviceBufSize`、L1/L2 swap、cbusy、WRR/ratio routing |
| `fc_config.csv` | leaf-tag/i-tag/流控开关（按 ring 过滤） |
| `nixbar_*.toml` | D2D/D2U Xbar（`mode`、端口使能、private/share buffer 深度与延迟） |

解析后必须生成：CS 邻接表、每 channel 的路由表、`portId→(ring,cs,port)`、RBRG 连接表、swap 主环集合。

## 7. 计数器与验收

| 计数器 | 口径 |
| --- | --- |
| `inject_flits[ch][sub]` | 设备→ring |
| `eject_flits[ch][sub]` | ring→设备 |
| `bytes[ch][sub]` | 64 B/flit 累加 |
| `credit_stall_cycles` | 因无 credit 未能注入 |
| `eject_stall_cycles` | 目的 NI 满/U-turn |
| `swap_l1/l2_count` | swap 触发次数与持续周期 |
| `rbrg_forward_flits` | 跨环转发 |
| `hop_count_hist` | 0/1/2-hop 分布 |
| `latency_hist` | inject→eject（ps） |

验收（`10`）：

1. 拓扑连接表与 12top `manyring.csv`/`Network_parameter*.csv` 逐项一致（端口数、连接点、swap 主环）。
2. 空载注入 → 全部弹出，credit 归零，无 flit 丢失/重复。
3. 单源单目的扫描：0/1/2-hop 路由与 ESL 的 hop 数一致。
4. af01：路由分布 100% 一致；flit 数误差 ≤1%；REQ p50 延迟 ≤5%。

## 8. 源码/配置索引

- `esl/MODEL/Ring/doc/ring_model_spec.md` §4-§12
- `esl/MODEL/Ring/include/{TMultiRing.h,chi_ring_common.h,TPortConfig.h}`；`src/{TMultiRing.cpp,TCsHighWay.cpp,TNetworkInterfaceBase.cpp,TNetworkInterfaceRbrg.cpp,TPortConfig.cpp}`
- `esl/MODEL/chi_interface/include/{CHIPort.h,ChiLink.h}`
- `parameter_AI_top/ring_cfg/{manyring.csv,Network_parameter*.csv,port_aic.toml,port_coc.toml}`
- `parameter_AI_bottom/ring_cfg/{manyring.csv,Network_parameter*.csv,port_ha.toml,port_3dio.toml,port_sllc_d2d.toml,nixbar_*.toml}`
- `esl/TOP/top_Davinci/script_tools/RingPerf/`（日志分析工具）
