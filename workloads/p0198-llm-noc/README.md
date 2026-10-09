# P-0198 · LLM 推理流量基线（bufferless ring NoC）

给 `tests/soc_sim` 用的 **sourced** 负载与可切换基线。不评价、不排序机制。

- 问题卡：P-0198（DV200 12 top + 2 bottom，CHI 四通道独立环，无缓冲双向环）
- 入口：`tests/soc_sim/run_soc.py`（本目录 `generate.py` 只发它已支持的 flag）
- 种子：`20260903`（[M-5 CRRF README](https://github.com/lukebest/ArchTeam/tree/main/sims/P-0198/M-5)）
- 数字纪律：有出处才写数；算出的标 **推导**；其余标 **假设** 并给一行理由。GPU 集群数字不能自动变成片上环输入。

## 一键复现（smoke）

```bash
python3 tests/esl_wrapper/bootstrap.py   # 首次
python3 workloads/p0198-llm-noc/generate.py --check
python3 workloads/p0198-llm-noc/generate.py --smoke --run --baselines none,srcfc
```

`--baselines none,srcfc,crrf` 会多一行 **CRRF unavailable**（不假装跑通）。  
对照臂（Dat 多播 / i-tag 8·16·32 / 发行序 / UturnConnect）见下表；一键：

```bash
python3 workloads/p0198-llm-noc/generate.py --smoke --run \
  --baselines none,dat_mcast,itag_8,itag_16,itag_32,issue_arrival,issue_longest,issue_shortest,uturn \
  --class kv_decode --class p2p_act --class tp_allgather --class counter_tiny_collective
```

产物：`out/p0198_llm_noc/smoke_results.json`。这些是 **smoke-only**，不是 12+2 信封，也不能当崩塌曲线。**不排序机制。**

`run_soc.py` 每次编译都跑 `verify_originals()`。本 PR **不改** `include/`、`src/`、RTL。`tests/soc_sim/platform/` 的改动在单独 commit；`gen_config.py` / `run_soc.py` 只暴露库里已有的 `itagThreshold` / `UturnConnect`。

## 开关（库旋钮或 platform；不改 ring model）

| id | 含义 | 怎么打开 | 是否可在 soc_sim 落地 |
|---|---|---|---|
| `none` | 无拥塞控制；itag 64；arrival | `--flow-control off --cc-scheme none` | 是。`docs/flowcontrol_setup.md` §10：`flowCtrl_En false`。**itag=64 与 arrival 的参照臂** |
| `srcfc` | 源端流控 | `--flow-control on --fc-profile hardware --cc-scheme none` | 是。§6.1 硬件表写到 top die Req 环 |
| `crrf` | M-5 CRRF | `--baseline crrf` | **否**。见下，勿当作已实现 |
| `dat_mcast` | 库内 Dat 多播（broadcast / allgather 扇出） | `SOC_SIM_DAT_MULTICAST=1`（`platform/Endpoint.h`） | 是。`TBridge.cpp:527` `m_isCoalesceSucc`。HA 合并同地址、同目的 die 的读 Dat。跨 die AIC 不合组 |
| `itag_8` / `itag_16` / `itag_32` | i-tag 阈值扫描 | `--itag-threshold 8\|16\|32` | 是。库开关，参照仍是 64（`none`/`srcfc`） |
| `issue_arrival` | 发行序 arrival / FCFS | `SOC_SIM_ISSUE_ORDER=arrival` | 是。与 `none` 同序；显式对照 |
| `issue_longest` | 发行序最长弧先发（LPT） | `SOC_SIM_ISSUE_ORDER=longest` | 是。`platform/TrafficGen.h` 按 HA raw 降序。假设 `H-ISSUE-HOPS-RAW` |
| `issue_shortest` | 发行序最短弧先发（SPT） | `SOC_SIM_ISSUE_ORDER=shortest` | 是。同上，升序 |
| `uturn` | 打开 UturnConnect 并报 eject_fail | `--uturn-connect` | 是。只写在空闲 CS（`H-UTURN-UNUSED-CS`）。设备 CS 打开会失联，不做 |
| `exp_srcfc` | 实验源端 FC 写到 **top Req+Dat** | `--flow-control on --fc-profile experiment_srcfc` | 是。库表 `EXP_FC`（rate 112）。**P-0221 文档组合臂**：leaf-tag 默认 on + itag 64 |
| `leaf_off` | 关掉 top Dat leaf-tag | `--leaf-tag off` | 是。省略 `sta_leaf_tag_*`，`dyn_leaf_tag_en false`（`TRingConfig` 默认） |
| `combo_exp_itag_8/16/32` | experiment_srcfc + leaf on + 该 i-tag | 上面两个 flag 一起 | 是。文档组合阈值是 64（`exp_srcfc`）；这三行是 8/16/32 扫描 |
| `sub_rr` | Rsp/Dat 子通道轮询 | `--sub-rr` | 是。默认 **off**（`Endpoint.h:72`）；off 时 `pick_sub` 永远走 sub 0，Dat1/Rsp1 空转。off 对照就是 `none` |
| `iar_false` | 设备口 `insertAfterRemoval=false` | `--insert-after-removal off` | 是。已有 TOML 字段。SLLC/ChangeRing 因 `TPortConfig.cpp:61` 保持 true。on 对照是 `none` |
| `lib_all_on` | 库开关全开，**未来卡的参照** | `--sub-rr` + `--fc-profile experiment_srcfc` + `--itag-threshold 16` + `--leaf-tag on` + `--insert-after-removal off` | 是。i-tag **16** 是 {8,16,32,64} 里种子均值 makespan 最低的（不是单一种子）。Uturn 默认 OFF。`sub_rr` 默认 OFF → Dat0 only。 |

配置文件：`configs/baseline_*.json`。

`srcfc` 用的是文档里的环上源端流控（`TRingConfig` 令牌桶），**不是** `collapse_batch.py` 里实验性的 `--cc-scheme srcfc --fc-profile experiment_srcfc`。

### 为何 CRRF 标 unavailable

M-5（ArchTeam `sims/P-0198/M-5`）把 Dat 环槽按 duty `{rebind-off, 3:1, 7:1, 15:1}` 绑到 Snp 环上：五态 FSM `IDLE / ARM_DRAIN / DRAIN / FLIP / STEADY`、SYNC drain / `epoch_committed`、ghost Dat 仍报 channel-id=Dat、越 accept-set 则 NACK 重注。

soc_sim 里 Dat 与 Snp 是两棵独立 `TNetwork`（仓库 `README.md` 对象层次；`sub_channel_cnt` req 1 / rsp 2 / snp 1 / dat 2）。`TRingConfig` / `CongestionCtrl` / `gen_config.py` **没有** bind-epoch 或 Dat 占 Snp `m_sendFlit` 的旋钮。要落地必须改锁定的 ChiRingFabric（`src/TCsHighWay.cpp`、`src/TNetwork.cpp`、`src/TRing.cpp`、`include/chi_ring_common.h`）。本 PR 不改这些文件，也不重算 `provenance/` 哈希。CRRF 今天只在 ArchTeam SimPy 树评估。

## 映射到 DV200（先读再看表）

| 项目 | 本树怎么用 | 标签 |
|---|---|---|
| CHI 事务 | 512 B / txn（`hardware_setup.md` §1.3 Req Size；README 基线） | sourced |
| beat | 64 B（`Endpoint.h` `kBeatBytes`）→ 512 B = 8 beat | sourced |
| 端点 | 12 top + 2 bottom 信封；每 top 10 个 AIC core（even+odd port），每 bottom 96 HA | sourced（`TDaw.h++` / `soc.cpp`） |
| 集合 rank | `10 × top_dies` 个 AIC core，**不是** 12 die，也不是 `Core_num=24` | 假设 `H-RANK-AIC` |
| 集合路径 | AIC → HA 写，再 AIC ← HA 读。**没有** AIC↔AIC P2P | sourced 实现；相对 GPU 是 假设 `H-HA-MEDIATED` |
| 注入 | 闭环 outstanding。信封读 512 / 写 256（§1.3）；smoke 16（M-5 README） | sourced 上限；不用 GPU GB/s（`H-INJECT-CLOSED-LOOP`） |
| 公式 `ceil(B/512)` | GPU 侧字节 → CHI txn 数 | 推导 |

`hardware_setup.md` §1.1 写 24 AIC/die，但 `gen_config.py` ASSUMPTIONS 与 `program_traffic` 只用 ConnectDev 的 10×2 端口。

## 特征表 · 推理（主评测）

默认模型：**Llama 2 70B decode**（论文 Table 1：70B、GQA、4k 上下文）。结构数字：dim=8192、80 层、64 head、8 KV head（LLaMA 论文 Table 2 的 65B 骨架 + Llama 2 GQA；官方权重转出的 HF config 见 [meta-llama/llama#423](https://github.com/meta-llama/llama/issues/423)）。`head_dim = dim/n_heads = 128`（`llama/model.py`）。dtype=2 B（`generation.py` `HalfTensor`）。

Decode 步长 **B=1、新 token S=1**：假设 `H-DECODE-B1S1`。

| 类 | 消息尺寸 | 注入 | 源→目的（DV200） | 大:小 | 来源 |
|---|---|---|---|---|---|
| **KV 搬运** `kv_decode` | **推导** 每 token KV `2×80×8×128×2 = 327680 B`（≈640×512 B txn）。信封扫描长度取 4096（Llama 2 Table 1 的 4k，**假设** `H-KV-SCAN-S` 把它当作已缓存前缀，不是测得平均前缀）。smoke 用 16 token（vLLM 常见 block）。分布：齐次 512 B CHI，不是 GPU 变长包。 | 闭环 outstanding。信封读 512。**不是** 从 NCCL/MLPerf 抄 GB/s。 | AIC → 本底 96 HA（KV 在 HBM）。每核扇出 1:96。返回 HA→3DIO→AIC（`summary.json` `return_path`）。读已有 KV；新 token 写入本 PR 未另开 write 作业（soc_sim 一次 run 一个 `op`）。 | 齐次 512 B | Kwon et al. PagedAttention (SOSP 2023, [arXiv:2309.06180](https://arxiv.org/abs/2309.06180)) §2–3 KV 布局；`llama/model.py` `cache_k/v`；尺寸公式见 `catalog.json` `formulas.kv_bytes_per_token` |
| **P2P / 分片** `p2p_act` | **推导** 激活 `[B,S,H]`：`1×1×8192×2 = 16384 B` = 32×512 B。 | 闭环 | **假设** `H-P2P-AS-BROADCAST`：用已有 `broadcast`（root 写 HA，其余 rank 读）。扇出 1:(N−1)。**未表达**：真 1-to-1 AIC↔AIC。Megatron/GPipe 的相邻 stage 单播被放大成 1-to-all。 | 齐次；与 15:1 混合点分开扫 | Megatron-LM [arXiv:1909.08053](https://arxiv.org/abs/1909.08053) Fig. 2–3 残差激活形状；NCCL `ncclSend`/`ncclRecv`（[Demystifying NCCL](https://arxiv.org/abs/2507.04786) §II-A3）在 soc_sim **无对应图案** |
| **权值重读** `weight_reread` | **推导** `70e9 × 2 B = 1.4e11 B`。smoke 缩成 `txns_per_pair=1` 的均匀读，**不是** 每 token 140 GB。 | 闭环读 512 | AIC → 96 HA，与 README 均匀读同拓扑。 | 齐次 512 B | Llama 2 Table 1 70B；fp16 见上。**假设** `H-WEIGHT-REREAD`：每 token 从 HBM 重读（140 GB ≫ `Cache_size` 192 MB/die，§1.1） |
| **TP AllReduce** `tp_allreduce` | **推导** 每层残差一次 AR：`1×1×8192×2 = 16384 B`（32 chunk）。Megatron 每层前向 **两次** AR（attn + MLP，Fig. 3）；本行是 **一次** 残差。层数倍增未打进单次 makespan。 | 闭环 | TrafficGen `allreduce`：各 rank 写自己的 cell → root 读 → root 写 → 其余读。扇入 N:1 再扇出 1:(N−1)，全部经 HA。 | 齐次 512 B cell；大消息用 `collective_chunks` | Megatron-LM Fig. 3；NCCL `ncclAllReduce` [docs](https://docs.nvidia.com/deeplearning/nccl/user-guide/docs/api/colls.html)；实现 `TrafficGen.h` `allreduce` |
| **TP AllGather 半边** `tp_allgather` | 与上相同的 `[B,S,H]` 字节（序列并行把 AR 拆成 AG+RS） | 闭环 | 各 rank 写 shard，**每个** rank 读所有 shard。扇出 N:N。`allgather` 已是 O(N²)，smoke 用 `chunks=4`。 | 齐次 | Korthikanti et al. 2022 [arXiv:2205.05198](https://arxiv.org/abs/2205.05198)（SP：AG before / RS after）；`TrafficGen.h` `allgather` |
| **TP ReduceScatter 半边** `tp_reducescatter` | 同上 16384 B | 闭环 | **假设** `H-RS-AS-REDUCE`：映射为已有 `reduce`（多写、root 读）。**未表达**：按 rank 切开的 RS 读扇出。 | 齐次 | Korthikanti 2022；NCCL `ncclReduceScatter`（count = per-rank 块）。soc_sim 无 RS 图案 |
| **MoE All-to-All** `moe_alltoall` | **推导** MoNTA：`I = B·S·H·BPE = 1·1·4096·2 = 8192 B` / 一次 AllToAll。Dispatch+combine = **两次** A2A（DeepSpeed-MoE / Speculative MoE）。**假设** `H-MOE-K-VOLUME`：主数字不乘 Mixtral top-2。 | 闭环 | TrafficGen `alltoall`：每 src 为每 dst 写 cell，每 dst 从每 src 读。N:N 经 HA。Mixtral 8 expert **不等于** 10 core/die（`H-RANK-AIC`）。 | 齐次；8192/512=16 chunk。smoke 用 `chunks=1`（O(N²)） | Mixtral Table 1 [arXiv:2401.04088](https://arxiv.org/abs/2401.04088)；MoNTA [arXiv:2411.00662](https://arxiv.org/abs/2411.00662) `I=b*s*h*BPE`；Speculative MoE [arXiv:2503.04398](https://arxiv.org/abs/2503.04398) 两次 all2all |
| **15:1 混合** `mix_15_1` | 大 **7680 B** = 15×512；小 **512 B**。**推导** 自 CHI 512 B × 15。8192 B 是本仓库 `collapse_settings.json` 里 broadcast/allreduce 的文档尺寸，本混合点用 15×512 以严格等于 15:1。 | 闭环；**顺序两次** `run_soc`（`H-NO-SIMULTANEOUS-MIX`） | 与 `tp_allreduce` 相同 | **15:1**（cell 尺寸）。**假设** `H-MIX-15-1`：不是论文测得的包长直方图；15 同时对齐 M-5 Dat:Snp 15:1 扫描粒度 | `collapse_settings.json` 8192 B；`hardware_setup` 512 B；M-5 duty 15:1 |

NCCL 协议（Simple / LL / LL128）见 Hu et al. *Demystifying NCCL* Table I（[arXiv:2507.04786](https://arxiv.org/abs/2507.04786)）。协议阈值随拓扑变化，**没有**写成 DV200 注入率。

## 反例（防止过拟合）

| 类 | 为何是反例 | soc_sim | 来源 |
|---|---|---|---|
| `counter_uniform_read` | 纯均匀读：无集合扇入，与 KV/权值同拓扑。机制若只优化 AllReduce 应在此露馅。 | `--traffic-pattern uniform --op read` | README 信封：46080 txn、makespan 4403.2 ns、之后崩到 2.8–3.4 TB/s。smoke **不**复现这条曲线。 |
| `counter_tiny_collective` | 单 cell 512 B AllReduce：时延型，不是带宽型。大 chunk / 15:1 上好看的机制可能在这里变差。 | `allreduce` `collective_chunks=1` | 与上同一 `allreduce` 图案；尺寸是 CHI 最小请求 512 B。 |

Prefill 重流量（长序列、大 AllReduce）按 `workloads/README.md` 也是反例，本轮不建表。

## 训练集合（次要 / TODO）

大块训练 AllReduce / AllGather / ReduceScatter / All-to-All 不建第二张表。若后续要补：消息尺寸走 NCCL 文档 + Megatron/DeepSpeed 训练 batch，**仍然**必须经 512 B 映射，且不得把集群总线带宽写成环上 `inject_prob`。

## smoke 怎么跑、怎么读

| 项 | smoke 值 | 标签 |
|---|---|---|
| `--top-dies` | 2 | 假设 `H-SMOKE-BBOX`（信封是 12） |
| `--outstanding` | 16 | sourced：M-5 smoke |
| `--txns-per-pair` | 1 | smoke 缩尺 |
| `--cycles` | 80000 | 假设：够 2-die 闭环小作业结束；`all_done` 会提前停 |
| `--inject-seed` | 20260903 | sourced：M-5 |
| `collapsed_smoke` | `done < expected` 或 abort | 假设 `H-SMOKE-COLLAPSE`（≠ `collapse_batch` 的 0.85×peak） |

Makespan = `max(last_done_ns) − min(first_issue_ns)`，与 `makespan_report.py` `global_makespan` 相同（`group_summary.csv`）。

尾延迟：`p99_txn_ns` = `events.csv` 里 txn 完成（read=`dat_lat`，write=`rsp_lat`）的 p99，再 ×0.2 ns/cycle。按流量类一行。`p99_group_max_ns` 是 `group_summary.csv` 各组 `lat_p99` 的最大值。

`eject_fail_inflight_snapshot`：`ring_occ.csv` 结束时仍在 highway 上的 flit 的 `eject_failed_times` 之和（快照，不是寿命）。  
`eject_fail_lifetime_aic_coc_up`：`core_ring_counts.csv` 的 `eject_fail`（AIC/COC UP 口 `m_outputFailCntList` 寿命计数）。

## 本树表达不了的东西（诚实清单）

| 现象 | 状态 |
|---|---|
| M-5 CRRF Dat:Snp rebind | 开关在，**unavailable**。SimPy：ArchTeam `sims/P-0198/M-5` |
| 真 AIC↔AIC P2P / NCCL sendrecv | 无图案；P2P 行用 broadcast 代理 |
| ReduceScatter 按 rank 切分 | 无图案；用 `reduce` 代理 |
| 同一 run 里 8192 B 与 512 B 同时注入 | `bytes_per_txn` 全局；15:1 是顺序作业 |
| 开环崩塌曲线 | 不在 smoke 范围；见 `tests/soc_sim/collapse_settings.json` |
| 权重缓存命中 / HBM 时序 / 一致性 | 超出 soc_sim（README Scope） |
| 设备口上的 UturnConnect | **不做**。库要求 U-turn CS 不挂设备；本臂只写空闲 CS |
| 用真实 hop 排序发行序 | **未做**。要读 ring router map 就得离开 platform/。用 HA raw（`H-ISSUE-HOPS-RAW`） |

## 文件

| 路径 | 作用 |
|---|---|
| `catalog.json` | 全部数字、公式、假设 id |
| `generate.py` | 生成 / 跑 smoke / `--check` |
| `configs/baseline_*.json` | 对照臂开关 |
| `../../tests/soc_sim/run_soc.py` | 唯一执行器 |
| `../../tests/soc_sim/gen_config.py` | `--itag-threshold` / `--uturn-connect`（库开关） |
| `../../tests/soc_sim/platform/TrafficGen.h` | 发行序（单独 commit） |
| `../../tests/soc_sim/platform/Endpoint.h` | Dat 多播激活（单独 commit） |

```bash
python3 workloads/p0198-llm-noc/generate.py --list
python3 workloads/p0198-llm-noc/generate.py --smoke --emit-cmd --baselines none,srcfc,crrf
python3 workloads/p0198-llm-noc/generate.py --smoke --emit-cmd --baselines dat_mcast,itag_8,issue_longest,uturn --class p2p_act
```
