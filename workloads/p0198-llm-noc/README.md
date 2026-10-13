# P-0198 · LLM 推理流量基线（bufferless ring NoC）

给 `tests/soc_sim` 用的 **sourced** 负载与可切换基线。不评价、不排序机制。

## 闸门（option A · 船长 18:21 CST）

**否：非单根集合（ring / hier）+ `lib_all_on` + os=512 下，没有任何一个 die × 一个环跨过审计四条件饥饿线。** 两个挂接（`aic_down_1x2`、`rsv_up_plus_down`）都是 0 条。416/416 作业 `done==expected`。未扩 12+2。未改 ring model。

过线清单：**空。**

最近的半环/端点（`lib_all_on`，非单根池，Dat，半环除非注明）：

| 条件 | 定义 | 最近的一条（aic die2 r0 dat cc half） |
|---|---|---|
| (a) S0 | 一个 die × 一个环 | **die=2，ring=0** |
| (b) S1 | R−3SE > 1.10 且 ≥7/8 种子 R>1 | **R=0.528，R−3SE=0.233，1/8** — 不过 |
| (c) S2 | downstream ≥ 1.0 | **0.211** — 不过 |
| (d) S3 | downstream − upstream ≥ 0.5 | **−0.189** — 不过 |

`rsv_up_plus_down` 最近 Dat 端点 down=0.287（aic die1 r0 cw），同样不过 S2。单根对照臂仍然过线（root 所在 die 的 3DIO Dat cc；root=5 时 `rsv` die1 r1 cw half 也过）。表：`tables/option_a_starvation.csv`。集合映射：`COLLECTIVES.md`。lat=1 死锁：`LAT1_DEADLOCK.md`。

`rsv_up_plus_down` **不在** r2 `TOP_3DIO_CANDIDATES` 表里。本回合定义并开机：`0x50–0x52` UP 1×2 挂 reserved CS 9/10/20（`noc_setup.md:90`）+ `0x53–0x57` DOWN 1×2 挂 AIC CS 0,2,4,6,8（`:123-124`）。`reserved_up_1x2` 单独崩在 `TBridge.cpp:502`。

SHA of this report: `e1add1baf3a8941cd0b22b8b781ec9d8675cddd6`.

## 闸门（os=512 · 船长 16:20 CST）

**是：校正挂接后，`lib_all_on` / os=512，top 3DIO Dat ring0 cc 在 die 1 上仍然饥饿。die 2 不饿。** 两个能开机的挂接（`aic_down_1x2`、`coc_down_1x2`）结论相同。未扩 12+2。

主数字（`aic_down_1x2`，与审计同一组 AIC CS；半环指标，与审计 §2.5 同口径；dest-shuffle 8 种子 × 全部推理类）：

| 条件 | 定义 | 数 |
|---|---|---|
| (a) S0 同质池 | 一个 die × 一个环 | **die=1，ring=0** |
| (b) S1 统计 | R−3SE > 1.10 且 ≥7/8 种子 R>1 | **R=5.678，R−3SE=3.460，8/8** |
| (c) S2 下游绝对值 | downstream ≥ 1.0 阻塞周期/注入 | **2.096** |
| (d) S3 斜率 | downstream − upstream ≥ 0.5 | **1.727**（2.096 − 0.369） |

端点指标同一行也过线：downstream=2.070，R=28.72，R−3SE=9.73，Δ=1.998，8/8。die 2 ring0 cc：downstream=0.160，S1/S2/S3 都不过。

`coc_down_1x2` die1 ring0 cc 半环：downstream=**1.119**，R−3SE=**8.057**，Δ=**1.040**，8/8，同样过线。

过线的 die×ring×direction（半环或端点任一过 S0–S3）见下。角色 `dio_top` = top-die 3DIO 半边（与 bottom `dio_bot` 分列）。

**`lib_all_on` os=512**
- `aic_down_1x2`：die1 r0 dat cc；die1 r1 dat cc
- `coc_down_1x2`：die1 r0 dat cc；die1 r1 dat cc；die1 r1 dat cw

**`none` os=512**
- `aic_down_1x2`：die1 r0 dat cc（仅半环；端点 CS0 下陷，down=0.387 不过 S2，与审计 §2.5 相同）；die1 r1 dat cc（半环）；die1 r1 dat cw（端点）
- `coc_down_1x2`：die1 r0/r1 dat cc；die1 r0/r1 dat cw

旧「3DIO Dat H r0 cw 1.785」→ **dio_top Dat ring0 cw**（去掉 bottom 混池后 os16 是 1.45，下游 0.17，**不过 S2**）。方向仍是 cw。os=512 过线的是 **cc，不是 cw**；die 从混 die 拆开后是 **die1，不是 die2**。表：`tables/os512_starvation_line.csv`。挂接候选与 file:line：`TOP_3DIO_CANDIDATES.md`。

os16/128 比值、LOO 归因本轮未跑完；**不写**「收益全部来自 sub_rr」。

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

**CRRF is closed** for this baseline (no Snp traffic; mix_15_1 is sequential allreduce cell-chunks, not Dat:Snp; no bind-epoch). No further effort.

对照臂（Dat 多播 / i-tag 8·16·32 / 发行序 / UturnConnect）见下表；一键：

```bash
python3 workloads/p0198-llm-noc/generate.py --smoke --run \
  --baselines none,dat_mcast,itag_8,itag_16,itag_32,issue_arrival,issue_longest,issue_shortest,uturn \
  --class kv_decode --class p2p_act --class tp_allgather --class counter_tiny_collective
```

产物：`out/p0198_llm_noc/smoke_results.json`。这些是 **smoke-only**，不是 12+2 信封，也不能当崩塌曲线。**不排序机制。**

### 审计 3-seed 推理重跑（smoke bbox）

Arms `none/srcfc/dat_mcast/itag_8/16/32/issue_arrival/longest/shortest/uturn` × 推理类 × seeds `20260903,20260911,20260923`。270/270 `done==expected`，collapsed=false。本 2-die bbox **种子 spread = 0**（每个 class×arm 三颗种子 makespan 完全相同），所以「落在种子区间内」的不可分辨项只有 **rel=1（same）**。非 1 的比值是确定性差值，仍只是 smoke，**不排序**。Dump：`/workspace/out/p0198_audit_infer/smoke_results.json`。

| class | none ms | srcfc | dat_mcast | itag_8 | itag_16 | itag_32 | arrival | longest | shortest | uturn |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| kv_decode | 1060.6 | 1 (same) | 1 (same) | 0.968 | 0.934 | 1.040 | 1 (same) | 0.950 | 1 (same) | 0.960 |
| weight_reread | 1060.6 | 1 (same) | 1 (same) | 0.968 | 0.934 | 1.040 | 1 (same) | 0.950 | 1 (same) | 0.960 |
| p2p_act | 3249.2 | 1 (same) | 0.938 | 1 (same) | 1 (same) | 1 (same) | 1 (same) | 1 (same) | 1 (same) | 1.004 |
| tp_allreduce | 9066.6 | 1 (same) | 0.986 | 1.005 | 0.996 | 1.014 | 1 (same) | 0.987 | 1 (same) | 0.991 |
| tp_allgather | 3589.2 | 1 (same) | 0.919 | 0.971 | 0.948 | 0.983 | 1 (same) | 0.914 | 1 (same) | 1.104 |
| tp_reducescatter | 5902.0 | 1 (same) | 1 (same) | 1.008 | 0.994 | 1.021 | 1 (same) | 0.980 | 1 (same) | 0.985 |
| moe_alltoall | 582.6 | 1 (same) | 1 (same) | 1.046 | 0.983 | 0.966 | 1 (same) | 1.149 | 1.175 | 1.048 |
| mix_15_1 large | 4523.2 | 1 (same) | 0.973 | 1.006 | 1.001 | 1.012 | 1 (same) | 0.962 | 1 (same) | 0.987 |
| mix_15_1 small | 597.2 | 1 (same) | 0.898 | 1 (same) | 1 (same) | 1 (same) | 1 (same) | 0.999 | 1 (same) | 1 (same) |

`srcfc` 与 `none` 在本 bbox 全部 same。`dat_mcast` 只在扇出类（p2p / allgather / mix / allreduce）上动 makespan；p2p/RS 行禁止当 p2p/RS 时延。worst-node 除 `p2p_act`（none 2870.6）外等于 makespan。p99 与 done 见 dump。

### 新臂 3-seed 推理（`sub_rr` / `exp_srcfc` / `leaf_off` / `iar_false` / combo / `lib_all_on`）

同一 smoke bbox、同一三颗种子、同一 `rel = arm/none` 格式。Dump：`/workspace/out/p0198_p0221` + `/workspace/out/p0198_liball`（`none` 行与审计表相同）。CSV：`tables/inference_new_arms.csv`。

**Spread = 0。这不是置信区间**（见 `H-SMOKE-SEED-DEAD`）。表里的数是确定性 makespan，写三颗种子只是复现了同一条轨迹。

| class | none ms / worst / p99 / done | sub_rr | exp_srcfc | leaf_off | iar_false | combo_8 | combo_16 | combo_32 | lib_all_on |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|
| kv_decode | 1060.6 / 1060.6 / 364.0 / 1920 | 0.924 | 1 same | 0.952 | 1.071 | 0.968 | 0.934 | 1.040 | 0.940 |
| weight_reread | 1060.6 / 1060.6 / 364.0 / 1920 | 0.924 | 1 same | 0.952 | 1.071 | 0.968 | 0.934 | 1.040 | 0.940 |
| p2p_act | 3249.2 / 2870.6 / 1586.8 / 640 | 0.878 | 1 same | 0.997 | 1.000 | 1 same | 1 same | 1 same | 0.879 |
| tp_allreduce | 9066.6 / 9066.6 / 1480.6 / 1920 | 0.931 | 1 same | 0.994 | 1.019 | 1.005 | 0.996 | 1.014 | 0.936 |
| tp_allgather | 3589.2 / 3589.2 / 1601.4 / 1680 | 1.033 | 1 same | 0.989 | 0.973 | 0.971 | 0.948 | 0.983 | 1.077 |
| tp_reducescatter | 5902.0 / 5902.0 / 1303.4 / 1280 | 0.961 | 1 same | 0.992 | 1.030 | 1.008 | 0.994 | 1.021 | 0.969 |
| moe_alltoall | 582.6 / 582.6 / 258.0 / 800 | 0.969 | 0.983 | 1.033 | 1.016 | 1.046 | 0.983 | 0.977 | 0.975 |
| mix_15_1 large | 4523.2 / 4523.2 / 1399.4 / 900 | 0.933 | 1 same | 0.993 | 1.004 | 1.006 | 1.001 | 1.012 | 0.935 |
| mix_15_1 small | 597.2 / 597.2 / 162.0 / 60 | 0.996 | 1 same | 1.008 | 1.010 | 1 same | 1 same | 1 same | 0.996 |

`exp_srcfc` 与 `none` 在本 bbox 几乎全部 same（只有 `moe_alltoall` 0.983）。`lib_all_on` 的 i-tag 是 **16**（见下）。**不排序。**

### 种子 spread = 0 的原因（`H-SMOKE-SEED-DEAD`）

`--inject-seed` **已经接到** `TrafficGen`：`generate.py` → `run_soc.py:257-258` → `soc_main.cpp` → `soc.cpp:552` → `TrafficGen.h:166`（`rng = inject_seed + rank * golden`）。

闭环 smoke **从不消费** 这个 rng。`bernoulli()`（`TrafficGen.h:394-397`）只在 `open_loop` 注入（`:410-411`）或 `hotspot_frac>0` 选目的（`:460`）时调用。本 bbox 是闭环 + `hotspot_frac=0`：目的是 cursor RR（`:469-470`），地址是 `0x100000+id*64`（`:489`），集合通信走预定 plan。`soc.cpp:568` 的 HA start offset 也是确定性的（不在 fair-game 里改）。

所以闭环默认流量完全确定。三颗种子不提供统计信息，**不能当成置信区间**。`SOC_SIM_DEST_SHUFFLE=1`（`H-DEST-SHUFFLE`）才消费 seed：洗目的表和集合 cell→HA / plan 序。关掉时已发表的 `none` 数字不变，仍标 deterministic-reference。

### 注入等待 / 下游饥饿（`pool.py` · mean-then-ratio）

Wait metric（显式）：`wait_cc` / `wait_cw` = `m_inputFailCntList[local][dir] / m_niInputCnt` = **blocked cycles per successful injection**，分方向。`(cc+cw)/succ` 标成 `wait_ratio_cc_plus_cw`（比值，不是周期）。∞（fail>0, succ=0）和 0/0 单列，不进均值。没有逐次注入分布；`cs_mean_second_largest` 是该环 N 个 CS 均值里第 2 大的（N=10 时即旧脚本 `percentile(...,99)` 的下标 8），**不要叫 p99**。

汇总：`last_over_first = mean(last) / mean(first)`（`pool.py`）。旧表 1.702 / 2.479 是**比值的算术平均**加上 kv/weight 重复，已作废。确定性 3-seed 参照仍在 `tables/inject_wait_ring_summary.csv`（标 **deterministic-reference**）。

新 dump（dest-shuffle 8 seeds，HA/3DIO 也测了）：`tables/inject_wait_pooled.csv`、`tables/lib_all_on_starvation.csv`。

**`lib_all_on`（含 `sub_rr`）下游饥饿还在吗（mean-then-ratio，dest-shuffle 8×inference）：**

| 口 | 环 | 方向 | pool | mean first → last | last/first | 下游 last>first？ |
|---|---|---|---|---|---|---|
| AIC Req | r0 | cc | all-inference | 0.053 → 0.063 | 1.179 | 轻微；未过 1.2 |
| AIC Req | r0 | cw | all-inference | 0.138 → 0.132 | 0.952 | 否 |
| AIC Req | r0 | sum | all-inference | 0.191 → 0.194 | 1.015 | 否 |
| AIC Req | r1 | cc | all-inference | 0.054 → 0.061 | 1.127 | 否 |
| AIC Req | r1 | cw | all-inference | 0.126 → 0.141 | 1.117 | 否 |
| AIC Req | r1 | sum | all-inference | 0.180 → 0.202 | 1.120 | 否 |
| AIC Req | r0 | sum | uniform | 0.086 → 0.066 | 0.771 | 否（旧 1.702 是汇总伪影） |
| AIC Req | r1 | sum | uniform | 0.067 → 0.044 | 0.659 | 否（旧 2.479 是汇总伪影） |
| AIC Dat | r0 | cc/cw/sum | all-inference | 1.85/2.43/4.29 → 1.28/1.94/3.21 | 0.69 / 0.80 / 0.75 | 否 |
| AIC Dat | r1 | cc/cw/sum | all-inference | 1.65/2.22/3.87 → 1.37/2.11/3.48 | 0.83 / 0.95 / 0.90 | 否 |
| HA Dat | V 12–26 | sum | all-inference | ≤0.067 → ≤0.021 | 0.31–1.04；若干 first=0 last>0 进 **∞ 列**（last≤0.021） | 否（有限样本） |
| 3DIO Dat | H r0 | cw | all-inference | 0.096 → 0.172 | **1.785** | **作废（混池伪影）** → `dio_top` Dat r0 cw；见文首闸门 |
| AIC Rsp / Snp | — | — | — | 无注入 | — | 未测，不是「无饥饿」 |

对照：`none` 的 all-inference AIC Req/Dat 各方向 last/first 都在 1.51–3.70（starve=True）。`lib_all_on` 去掉了 AIC 斜坡；**3DIO Dat r0 cw 仍 last>first**。

### dest-shuffle 8 种子（`H-DEST-SHUFFLE`）与审计阈

口径（审计 §2.1，原文）：**有效 ⇔ |1 − r| > T_c，T_c = max(3·ε_c, 2%). ε_c = 该类在 P-os 下比值的最大半幅（kv 再与 P-seed 配对 sd 取大）。实测 T：kv 0.106、p2p 0.02、allreduce 0.02、allgather 0.096、RS 0.02、moe 0.092、mix_L 0.04、mix_S 0.02。**

`SOC_SIM_DEST_SHUFFLE=1` 洗 uniform 目的表和集合 cell→HA / plan 序；关掉则保持已发表的确定性轨迹（标 **deterministic-reference**）。种子 `20260903,11,23,31,41,53,67,79`。Dump：`out/p0198_shuf8`；表 `tables/dest_shuffle_spread.csv`、`tables/dest_shuffle_rel_to_none.csv`。

dest-shuffle 下 **超过 T 的旋钮**（mean rel to none，同种子）：

| arm | class | mean rel [min,max] | T_c | call |
|---|---|---|---|---|
| `sub_rr` | p2p_act | 0.966 [0.931, 0.998] | 0.02 | **+** |
| `lib_all_on` | p2p_act | 0.963 [0.927, 0.979] | 0.02 | **+** |

其余 dest-shuffle 行都是 `~`（含 allreduce 0.984、RS 0.989、mix_L 0.989；|1−r| 未过 T）。确定性参照里签过的 AR/RS/mix_L 0.931/0.961/0.933 **在 dest-shuffle 下不再过阈**。kv / weight 仍不过 kv 的 T=0.106。

### outstanding 16 / 128 / 512（FC 是否触发）

`tables/outstanding_fc_os.csv`。`fc_blocked` = NI `m_injectFailCntAll − m_injectFailCntNoFlowCtrl`。

| os | kv none | kv srcfc | kv exp_srcfc | kv lib_all_on | AR 四臂 |
|---|---|---|---|---|---|
| 16 | fc=0 / 1060.6 | 0 / 1060.6 | 0 / 1060.6 | 0 / 996.6 | 全部 fc=0 |
| 128 | 0 / 1072.6 | **5** / 1072.6 | **45** / 1073.2 | **87** / 866.6 | 全部 fc=0 |
| 512 | 0 / 1072.6 | **5** / 1072.6 | **45** / 1073.2 | **87** / 866.6 | 全部 fc=0（lib AR 5503 vs none 6695） |

os=16 流控未触发（与审计一致）。os≥128 时 kv 的 srcfc / exp_srcfc / lib_all_on **FC 计数 > 0**。AR 到 512 仍 fc=0。

### kv_decode ≠ weight_reread

dest-shuffle 后两者不再是同一条命令：kv `txns_per_pair=1`、地址 `0x200000`、步长 1；weight `txns_per_pair=4`（**假设** `H-WEIGHT-SMOKE-SCALE`）、地址 `0x80000000`、步长 7（**假设** `H-WEIGHT-DEST-STRIDE`）。none 均值 956 ns vs 3448 ns；weight 7680 txn vs kv 1920。

### `lib_all_on` leave-one-out（对照 = `sub_rr` ON）

`tables/loo_vs_sub_rr.csv`。dest-shuffle 8 种子。过 T 的只有 **去掉 `sub_rr`**（变慢）：p2p 1.032、AR 1.024、RS 1.020。`loo_no_itag16` / `loo_no_iar` / `loo_no_exp_srcfc` 以及 `lib_all_on` 本身相对 `sub_rr` 全是 `~`。

### 一圈环时延（生成配置的 Link LAT 求和）

源：`out/p0198_liball/kv_decode_lib_all_on/config/parameter_AI_{top,bottom}/ring_cfg/Network_parameter{N}.csv`，对每条 `Link CS i 1 CS j 0 LAT WT` 求和（writer `gen_config.py:251-259` `link_lines`；偶和 `gen_config.py:262-274`）。表：`tables/one_lap_times.csv`。

| 环 | CS | 算出的 lap | 导演期望 | 差 |
|---|---:|---:|---|---|
| Top 0, 1 | 21 | 42 | 42 | **无** |
| Bottom H 2,3,6,7,8,9 | 24 | 72 | ~72–76 | **无** |
| Bottom H 0,1,4,5,10,11 | 25 | 76 | ~72–76 | **无**（25×3=75 奇，`even_sum` +1；环 0 文档链已经是 76） |
| Bottom V 14–25 | 33 | 132 | 132 | **无** |
| Bottom V 12, 13 | 37 | 148 | 148 | **无** |
| Bottom V 26, 27 | 38 | 152 | 152 | **无** |

### `lib_all_on` 选用的 i-tag

**16。** 证据：`{8,16,32,64}` 里 10 个推理+反例类的 **class-mean** makespan 最低（2801.7 vs itag_8 2839.1 / itag_32 2876.1 / itag_64 2843.5 / none 2844.5）。不是单一种子，也 **不是种子 CI**（三条轨迹相同）。推理-only combo 表上 `combo_16` 在 kv/weight/allgather/allreduce/RS 最低或并列最低；moe 上 `combo_32` 好 0.006 rel。配置：`configs/baseline_lib_all_on.json`。

`run_soc.py` 每次编译都跑 `verify_originals()`。本 PR **不改** `include/`、`src/`、RTL。

**范围（显式）：**
- `tests/soc_sim/platform/Endpoint.h` — Dat 多播标志；`reset_route` 不再清 `CHIControl`（根因：3DIO 重注入清 ctrl，丢 multicast 元数据）。`sub_rr` 默认 off。
- `tests/soc_sim/platform/TrafficGen.h` — 发行序 longest/shortest（HA raw）。
- `tests/soc_sim/gen_config.py` / `run_soc.py` — **platform 外、仅透传已有库开关，默认值不变**：`--itag-threshold`（默认 64）、`--uturn-connect`（默认 off）、后来的 `--leaf-tag`（默认 on）、`--insert-after-removal`（默认 on）。none 臂行为与改前一致。

## 开关（库旋钮或 platform；不改 ring model）

| id | 含义 | 怎么打开 | 是否可在 soc_sim 落地 |
|---|---|---|---|
| `none` | 无拥塞控制；itag 64；arrival | `--flow-control off --cc-scheme none` | 是。`docs/flowcontrol_setup.md` §10：`flowCtrl_En false`。**itag=64 与 arrival 的参照臂** |
| `srcfc` | 源端流控 | `--flow-control on --fc-profile hardware --cc-scheme none` | 是。§6.1 硬件表写到 top die Req 环 |
| `crrf` | — | — | **closed**。一句话：本 baseline 不做 CRRF / 15:1 Snp KILL。 |
| `dat_mcast` | 库内 Dat 多播（broadcast / allgather 扇出） | `SOC_SIM_DAT_MULTICAST=1`（`platform/Endpoint.h`） | 是。修后 p2p 640/640、allgather 1680/1680。根因：3DIO `reset_route` 曾清 `ctrl`，multicast 元数据在跨 die 时丢失（不是 cycle cap / 死锁） |
| `itag_8` / `itag_16` / `itag_32` | i-tag 阈值扫描 | `--itag-threshold 8\|16\|32` | 是。库开关，参照仍是 64。扫描点是 **假设** `H-ITAG-SWEEP`（文档只写 64） |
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
| `loo_no_subrr` / `loo_no_itag16` / `loo_no_iar` / `loo_no_exp_srcfc` | `lib_all_on` 每次去掉一个组件 | 见 `configs/baseline_loo_*.json` | 是。消融对照是 **`sub_rr` ON**，不是 `none` |

配置文件：`configs/baseline_*.json`。

`srcfc` 用的是文档里的环上源端流控（`TRingConfig` 令牌桶），**不是** `collapse_batch.py` 里实验性的 `--cc-scheme srcfc --fc-profile experiment_srcfc`。

**CRRF is closed.** No Snp generator, no 15:1 KILL work, no bind-epoch. `mix_15_1` is sequential allreduce cell-chunks and does not produce Snp.

## 映射到 DV200（先读再看表）

| 项目 | 本树怎么用 | 标签 |
|---|---|---|
| CHI 事务 | 512 B / txn（`hardware_setup.md` §1.3 Req Size；README 基线） | sourced |
| beat | 64 B（`Endpoint.h` `kBeatBytes`）→ 512 B = 8 beat | sourced |
| 端点 | 12 top + 2 bottom 信封；每 top 10 个 AIC core（even+odd port），每 bottom 96 HA | sourced（`TDaw.h++` / `soc.cpp`） |
| 集合 rank | `10 × top_dies` 个 AIC core，**不是** 12 die，也不是 `Core_num=24` | 假设 `H-RANK-AIC` |
| 集合路径 | AIC → HA 写，再 AIC ← HA 读。**没有** AIC↔AIC P2P | sourced 实现；相对 GPU 是 假设 `H-HA-MEDIATED` |
| 注入 | 闭环 outstanding。信封读 **512 = 128×4**、写 **256 = 64×4**（§1.3 四口求和，**推导**）；smoke 16（M-5 README） | 信封 推导；smoke sourced；不用 GPU GB/s（`H-INJECT-CLOSED-LOOP`） |
| 公式 `ceil(B/512)` | GPU 侧字节 → CHI txn 数 | 推导 |

`hardware_setup.md` §1.1 写 24 AIC/die，但 `gen_config.py` ASSUMPTIONS 与 `program_traffic` 只用 ConnectDev 的 10×2 端口。

## 特征表 · 推理（主评测）

默认模型：**Llama 2 70B decode**（论文 Table 1：70B、GQA、4k 上下文）。结构数字：dim=8192、80 层、64 head、8 KV head（LLaMA 论文 Table 2 的 65B 骨架 + Llama 2 GQA；官方权重转出的 HF config 见 [meta-llama/llama#423](https://github.com/meta-llama/llama/issues/423)）。`head_dim = dim/n_heads = 128`（`llama/model.py`）。dtype=2 B（`generation.py` `HalfTensor`）。

Decode 步长 **B=1、新 token S=1**：假设 `H-DECODE-B1S1`。

| 类 | 消息尺寸 | 注入 | 源→目的（DV200） | 大:小 | 来源 |
|---|---|---|---|---|---|
| **KV 搬运** `kv_decode` | **推导** 每 token KV `2×80×8×128×2 = 327680 B`（=640×512 B txn）。信封扫描长度取 4096（**假设** `H-KV-SCAN-S`）。**smoke 实际发出的不是 16 token**：`uniform` + `txns_per_pair=1` → 10×2×96 = **1920 txn ≈ 3 token**（**假设** `H-KV-SMOKE-SCALE`）。vLLM block=16 未实现。 | 闭环 outstanding。信封读 512（**推导** 128×4）。**不是** 从 NCCL/MLPerf 抄 GB/s。 | AIC → 本底 96 HA（KV 在 HBM）。每核扇出 1:96。返回 HA→3DIO→AIC。 | 齐次 512 B | Kwon et al. PagedAttention (SOSP 2023, [arXiv:2309.06180](https://arxiv.org/abs/2309.06180)) §2–3 KV 布局；`llama/model.py` `cache_k/v`；`catalog.json` `formulas.kv_bytes_per_token` |
| **P2P / 分片** `p2p_act` | **推导** 激活 `[B,S,H]`：`1×1×8192×2 = 16384 B` = 32×512 B。 | 闭环 | **假设** `H-P2P-AS-BROADCAST`：用已有 `broadcast`（root 写 HA，其余 rank 读）。扇出 1:(N−1)。偏差：相对相邻-stage 单播约 **10× txn** + **单 HA 热点**（cell 0 → 一个 HA）。**禁止**当 p2p 时延/带宽。**未表达**：真 1-to-1 AIC↔AIC。 | 齐次 | Megatron-LM [arXiv:1909.08053](https://arxiv.org/abs/1909.08053) Fig. 2–3；NCCL sendrecv 在 soc_sim **无对应图案** |
| **权值重读** `weight_reread` | **推导** `70e9 × 2 B = 1.4e11 B`。smoke 缩成 `txns_per_pair=1` 的均匀读，**不是** 每 token 140 GB。 | 闭环读 512 | AIC → 96 HA，与 README 均匀读同拓扑。 | 齐次 512 B | Llama 2 Table 1 70B；fp16 见上。**假设** `H-WEIGHT-REREAD`：每 token 从 HBM 重读（140 GB ≫ `Cache_size` 192 MB/die，§1.1） |
| **TP AllReduce** `tp_allreduce` | **推导** 每层残差一次 AR：`1×1×8192×2 = 16384 B`（32 chunk）。Megatron 每层前向 **两次** AR（attn + MLP，Fig. 3）；本行是 **一次** 残差。层数倍增未打进单次 makespan。 | 闭环 | TrafficGen `allreduce`：各 rank 写自己的 cell → root 读 → root 写 → 其余读。扇入 N:1 再扇出 1:(N−1)，全部经 HA。 | 齐次 512 B cell；大消息用 `collective_chunks` | Megatron-LM Fig. 3；NCCL `ncclAllReduce` [docs](https://docs.nvidia.com/deeplearning/nccl/user-guide/docs/api/colls.html)；实现 `TrafficGen.h` `allreduce` |
| **TP AllGather 半边** `tp_allgather` | 与上相同的 `[B,S,H]` 字节。推导 chunk = 32；smoke 用 **4**（**假设** `H-AG-CHUNKS-4`：O(N²) 保 tiny，实际 2 KB/rank 不是 16 KB） | 闭环 | 各 rank 写 shard，**每个** rank 读所有 shard。扇出 N:N。 | 齐次 | Korthikanti et al. 2022 [arXiv:2205.05198](https://arxiv.org/abs/2205.05198)；`TrafficGen.h` `allgather` |
| **TP ReduceScatter 半边** `tp_reducescatter` | 同上 16384 B | 闭环 | **假设** `H-RS-AS-REDUCE`：映射为已有 `reduce`（多写、root 读）。偏差：全部读落到 root AIC（eject 热点 + outstanding=16 串行），makespan 偏悲观。**禁止**当 SP RS 时延。**未表达**：按 rank 切开的 RS。 | 齐次 | Korthikanti 2022；soc_sim 无 RS 图案 |
| **MoE All-to-All** `moe_alltoall` | **推导** MoNTA：`I = 1·1·4096·2 = 8192 B`（16 chunk）。smoke 用 **chunks=1**（**假设** `H-MOE-CHUNKS-1`：O(N²) 保 tiny）。**假设** `H-MOE-K-VOLUME`：主数字不乘 Mixtral top-2。 | 闭环 | TrafficGen `alltoall`：N:N 经 HA。Mixtral 8 expert **不等于** 10 core/die。 | 齐次；推导 16 chunk，smoke 1 | Mixtral Table 1；MoNTA `I=b*s*h*BPE` |
| **AllReduce cell-chunk 15:1** `mix_15_1` | 大 **7680 B** = 15×512；小 **512 B**。**推导**。8192 B 是 MoE `I` / `collapse_settings` 的另一尺寸，**不是**本行大包。 | 闭环；**顺序两次** `run_soc`（`H-NO-SIMULTANEOUS-MIX`）。两次 run 无争用。 | 与 `tp_allreduce` 相同 | **15:1 cell-chunk 数**，不是包长比，**不是** Dat:Snp。**不可用于 CRRF 15:1 KILL**（`H-MIX-15-1`） | `hardware_setup` 512 B × 15 |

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
| `--outstanding` | 16 | sourced：M-5 smoke（本仓无法核外部 README） |
| `--txns-per-pair` | 1 | **假设** `H-SMOKE-BBOX`（缩尺，不是硬件字段） |
| `--cycles` | 80000 | **假设** `H-SMOKE-CYCLES`：够 2-die 闭环小作业结束；`all_done` 提前停。不是 cycle-cap「修」dat_mcast |
| `--inject-seed` | 20260903（另两颗 20260911/20260923） | sourced：M-5。**假设** `H-SMOKE-SEED-DEAD`：已接到 rng，闭环不消费；三颗种子不是 CI |
| `collapsed_smoke` | `done < expected` 或 abort | 假设 `H-SMOKE-COLLAPSE`（≠ `collapse_batch` 的 0.85×peak） |

Makespan = `max(last_done_ns) − min(first_issue_ns)`，与 `makespan_report.py` `global_makespan` 相同（`group_summary.csv`）。

尾延迟：`p99_txn_ns` = `events.csv` 里 txn 完成（read=`dat_lat`，write=`rsp_lat`）的 p99，再 × `Endpoint.h:18` `kSimStepNs`（0.2 ns/cycle）。按流量类一行。`p99_group_max_ns` 是 `group_summary.csv` 各组 `lat_p99` 的最大值。

`eject_fail_inflight_snapshot`：`ring_occ.csv` 结束时仍在 highway 上的 flit 的 `eject_failed_times` 之和（快照，不是寿命）。  
`eject_fail_lifetime_aic_coc_up`：`core_ring_counts.csv` 的 `eject_fail`（AIC/COC UP 口 `m_outputFailCntList` 寿命计数）。

## 本树表达不了的东西（诚实清单）

| 现象 | 状态 |
|---|---|
| M-5 CRRF Dat:Snp rebind / 15:1 Snp KILL | **closed**。本树无 Snp 流量，也不做这件事。 |
| 真 AIC↔AIC P2P / NCCL sendrecv | 无图案；P2P 行用 broadcast 代理（约 10× + 单 HA 热点） |
| ReduceScatter 按 rank 切分 | 无图案；用 `reduce` 代理（root eject 热点） |
| 同一 run 里 7680 B 与 512 B 同时注入 | `bytes_per_txn` 全局；mix_15_1 是顺序作业 |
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
| `tables/` | 新臂表、inject-wait CSV、一圈 lap、`os512_starvation_line.csv` |
| `TOP_3DIO_CANDIDATES.md` | top 3DIO 挂接候选与 file:line；开机的只有 DOWN 1×2 |
| `../../tests/soc_sim/run_soc.py` | 唯一执行器 |
| `../../tests/soc_sim/gen_config.py` | 透传 `--itag-threshold` / `--uturn-connect` / `--leaf-tag` / `--insert-after-removal`（默认不变） |
| `../../tests/soc_sim/platform/TrafficGen.h` | 发行序（单独 commit） |
| `../../tests/soc_sim/platform/Endpoint.h` | Dat 多播 + `reset_route` 保留 ctrl（单独 commit） |

```bash
python3 workloads/p0198-llm-noc/generate.py --list
python3 workloads/p0198-llm-noc/generate.py --smoke --emit-cmd --baselines none,srcfc
python3 workloads/p0198-llm-noc/generate.py --smoke --emit-cmd --baselines dat_mcast,itag_8,issue_longest,uturn --class p2p_act
```
